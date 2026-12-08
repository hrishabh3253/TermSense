"""Accounts: email + password, Google sign-in, sessions and personal API tokens.

- Passwords: salted scrypt (stdlib hashlib), constant-time comparison.
- Sessions: random token in an HttpOnly, SameSite=Lax cookie; only its SHA-256 is stored, so a
  database leak doesn't leak live sessions. Logout deletes it server-side.
- API tokens (for the browser extension): "ts_..." bearer tokens, also stored hashed.
- Google: OAuth 2 authorization-code flow with a random `state` cookie; the profile is read from
  Google's userinfo endpoint over TLS with the freshly issued access token.
- CSRF: every state-changing request needs the X-TermSense header, which a foreign site can't send
  without passing CORS (only browser extensions are allowed), plus SameSite=Lax cookies.
When accounts are off (local desktop app) everybody is the single built-in local user.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import re
import secrets
import threading
import time
from dataclasses import dataclass
from typing import Dict, List, Optional
from urllib.parse import urlencode

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import RedirectResponse
from pydantic import BaseModel
from sqlalchemy import select

from .db import LOCAL_EMAIL, ApiToken, AuthSession, Database, User

COOKIE = "ts_session"
STATE_COOKIE = "ts_oauth_state"
SESSION_DAYS = 30
EMAIL_RE = re.compile(r"^[^@\s]{1,64}@[^@\s]+\.[^@\s]{2,}$")
GOOGLE_AUTH = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN = "https://oauth2.googleapis.com/token"
GOOGLE_USERINFO = "https://openidconnect.googleapis.com/v1/userinfo"


# ---------------------------------------------------------------- password hashing

def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    n, r, p = 2 ** 14, 8, 1
    dk = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=n, r=r, p=p, dklen=32)
    b64 = lambda b: base64.b64encode(b).decode()  # noqa: E731
    return f"scrypt${n}${r}${p}${b64(salt)}${b64(dk)}"


def verify_password(password: str, stored: Optional[str]) -> bool:
    if not stored or not stored.startswith("scrypt$"):
        return False
    try:
        _, n, r, p, salt, dk = stored.split("$")
        expect = base64.b64decode(dk)
        got = hashlib.scrypt(password.encode("utf-8"), salt=base64.b64decode(salt),
                             n=int(n), r=int(r), p=int(p), dklen=len(expect))
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(got, expect)


def sha256(s: str) -> str:
    return hashlib.sha256(s.encode("utf-8")).hexdigest()


# ---------------------------------------------------------------- login throttling

class Throttle:
    """At most `limit` failed logins per key in `window` seconds (in memory, per process)."""

    def __init__(self, limit: int = 8, window: float = 900):
        self.limit, self.window = limit, window
        self._fails: Dict[str, List[float]] = {}
        self._lock = threading.Lock()

    def blocked(self, key: str) -> bool:
        with self._lock:
            now = time.time()
            recent = [t for t in self._fails.get(key, []) if now - t < self.window]
            self._fails[key] = recent
            return len(recent) >= self.limit

    def fail(self, key: str) -> None:
        with self._lock:
            self._fails.setdefault(key, []).append(time.time())

    def reset(self, key: str) -> None:
        with self._lock:
            self._fails.pop(key, None)


# ---------------------------------------------------------------- the auth service

@dataclass
class AuthConfig:
    enabled: bool = False
    public_url: str = ""
    google_client_id: str = ""
    google_client_secret: str = ""

    @property
    def google_enabled(self) -> bool:
        return self.enabled and bool(self.google_client_id and self.google_client_secret)

    @property
    def secure_cookies(self) -> bool:
        return self.public_url.startswith("https://")


class Credentials(BaseModel):
    email: str
    password: str
    name: str = ""


class PasswordChange(BaseModel):
    current: str = ""
    new: str


class TokenRequest(BaseModel):
    name: str = "Browser extension"


class Auth:
    def __init__(self, db: Database, config: AuthConfig, http: Optional[httpx.Client] = None):
        self.db = db
        self.config = config
        self.http = http or httpx.Client(timeout=15)
        self.throttle = Throttle()

    # ---- sessions

    def _start_session(self, response: Response, user_id: int) -> None:
        token = secrets.token_urlsafe(32)
        with self.db.session() as s:
            s.add(AuthSession(token_hash=sha256(token), user_id=user_id, expires=time.time() + SESSION_DAYS * 86400))
        response.set_cookie(COOKIE, token, max_age=SESSION_DAYS * 86400, httponly=True, samesite="lax",
                            secure=self.config.secure_cookies, path="/")

    def _user_from_request(self, request: Request) -> Optional[User]:
        authz = request.headers.get("authorization", "")
        with self.db.session() as s:
            if authz.lower().startswith("bearer "):
                tok = s.scalar(select(ApiToken).where(ApiToken.token_hash == sha256(authz[7:].strip())))
                if tok:
                    tok.last_used = time.time()
                    return s.get(User, tok.user_id)
                return None
            cookie = request.cookies.get(COOKIE)
            if cookie:
                sess = s.get(AuthSession, sha256(cookie))
                if sess and sess.expires > time.time():
                    return s.get(User, sess.user_id)
        return None

    def current_user(self, request: Request) -> User:
        """FastAPI dependency: the signed-in user (or the local user when accounts are off)."""
        if not self.config.enabled:
            return self.db.local_user()
        user = self._user_from_request(request)
        if not user:
            raise HTTPException(401, "Please sign in.")
        return user

    def optional_user(self, request: Request) -> Optional[User]:
        if not self.config.enabled:
            return self.db.local_user()
        return self._user_from_request(request)

    # ---- routes

    def router(self, require_header) -> APIRouter:
        r = APIRouter()
        cfg = self.config

        def need_accounts() -> None:
            if not cfg.enabled:
                raise HTTPException(400, "Accounts are turned off on this TermSense (single-user desktop mode).")

        @r.get("/api/auth/me")
        def me(request: Request):
            u = self.optional_user(request)
            return {"auth_enabled": cfg.enabled, "google_enabled": cfg.google_enabled,
                    "user": u.public() if u else None}

        @r.post("/api/auth/signup", dependencies=[Depends(require_header), Depends(need_accounts)])
        def signup(body: Credentials, response: Response):
            email = body.email.strip().lower()
            if not EMAIL_RE.match(email) or email == LOCAL_EMAIL:
                raise HTTPException(422, "Please enter a valid email address.")
            if len(body.password) < 8:
                raise HTTPException(422, "Use a password of at least 8 characters.")
            if len(body.password) > 200:
                raise HTTPException(422, "That password is too long.")
            with self.db.session() as s:
                if s.scalar(select(User).where(User.email == email)):
                    raise HTTPException(409, "An account with this email already exists. Try signing in.")
                u = User(email=email, name=body.name.strip()[:200], password_hash=hash_password(body.password))
                s.add(u)
                s.flush()
                uid, public = u.id, u.public()
            self._start_session(response, uid)
            return {"user": public}

        @r.post("/api/auth/login", dependencies=[Depends(require_header), Depends(need_accounts)])
        def login(body: Credentials, response: Response, request: Request):
            email = body.email.strip().lower()
            key = f"{email}"
            if self.throttle.blocked(key):
                raise HTTPException(429, "Too many failed attempts. Wait 15 minutes and try again.")
            with self.db.session() as s:
                u = s.scalar(select(User).where(User.email == email))
                ok = u is not None and verify_password(body.password, u.password_hash)
                if not ok and u is None:
                    verify_password(body.password, _DUMMY_HASH)  # same timing whether or not the email exists
            if not ok:
                self.throttle.fail(key)
                if u is not None and not u.password_hash and u.google_sub:
                    raise HTTPException(401, "This account uses Google sign-in. Use “Continue with Google”.")
                raise HTTPException(401, "Wrong email or password.")
            self.throttle.reset(key)
            self._start_session(response, u.id)
            return {"user": u.public()}

        @r.post("/api/auth/logout", dependencies=[Depends(require_header)])
        def logout(request: Request, response: Response):
            cookie = request.cookies.get(COOKIE)
            if cookie:
                with self.db.session() as s:
                    sess = s.get(AuthSession, sha256(cookie))
                    if sess:
                        s.delete(sess)
            response.delete_cookie(COOKIE, path="/")
            return {"ok": True}

        @r.post("/api/auth/password", dependencies=[Depends(require_header), Depends(need_accounts)])
        def change_password(body: PasswordChange, user: User = Depends(self.current_user)):
            if len(body.new) < 8 or len(body.new) > 200:
                raise HTTPException(422, "Use a password of 8–200 characters.")
            with self.db.session() as s:
                u = s.get(User, user.id)
                if u.password_hash and not verify_password(body.current, u.password_hash):
                    raise HTTPException(403, "Your current password is wrong.")
                u.password_hash = hash_password(body.new)
            return {"ok": True}

        @r.delete("/api/auth/account", dependencies=[Depends(require_header), Depends(need_accounts)])
        def delete_account(response: Response, user: User = Depends(self.current_user)):
            with self.db.session() as s:
                u = s.get(User, user.id)
                if u:
                    s.delete(u)  # analyses, questions, comparisons, sessions, tokens cascade
            response.delete_cookie(COOKIE, path="/")
            return {"ok": True}

        # ---- API tokens (browser extension)

        @r.get("/api/tokens")
        def list_tokens(user: User = Depends(self.current_user)):
            with self.db.session() as s:
                rows = s.scalars(select(ApiToken).where(ApiToken.user_id == user.id).order_by(ApiToken.created)).all()
                return [t.public() for t in rows]

        @r.post("/api/tokens", dependencies=[Depends(require_header)])
        def create_token(body: TokenRequest, user: User = Depends(self.current_user)):
            token = "ts_" + secrets.token_urlsafe(30)
            with self.db.session() as s:
                count = len(s.scalars(select(ApiToken.id).where(ApiToken.user_id == user.id)).all())
                if count >= 10:
                    raise HTTPException(400, "You already have 10 tokens. Delete one first.")
                t = ApiToken(user_id=user.id, name=(body.name.strip() or "Token")[:100],
                             token_hash=sha256(token), prefix=token[:10])
                s.add(t)
                s.flush()
                return {**t.public(), "token": token}

        @r.delete("/api/tokens/{token_id}", dependencies=[Depends(require_header)])
        def delete_token(token_id: int, user: User = Depends(self.current_user)):
            with self.db.session() as s:
                t = s.get(ApiToken, token_id)
                if not t or t.user_id != user.id:
                    raise HTTPException(404, "Not found")
                s.delete(t)
            return {"ok": True}

        # ---- Google

        def redirect_uri(request: Request) -> str:
            base = cfg.public_url or str(request.base_url).rstrip("/")
            return f"{base}/auth/google/callback"

        @r.get("/auth/google/login", include_in_schema=False)
        def google_login(request: Request):
            if not cfg.google_enabled:
                raise HTTPException(404, "Google sign-in is not configured.")
            state = secrets.token_urlsafe(24)
            url = GOOGLE_AUTH + "?" + urlencode({
                "client_id": cfg.google_client_id, "redirect_uri": redirect_uri(request), "response_type": "code",
                "scope": "openid email profile", "state": state, "prompt": "select_account",
            })
            resp = RedirectResponse(url, status_code=302)
            resp.set_cookie(STATE_COOKIE, state, max_age=600, httponly=True, samesite="lax",
                            secure=cfg.secure_cookies, path="/auth/google")
            return resp

        @r.get("/auth/google/callback", include_in_schema=False)
        def google_callback(request: Request, code: str = "", state: str = "", error: str = ""):
            if not cfg.google_enabled:
                raise HTTPException(404, "Google sign-in is not configured.")
            expected = request.cookies.get(STATE_COOKIE, "")
            if error or not code or not expected or not hmac.compare_digest(state, expected):
                return RedirectResponse("/login?error=google", status_code=302)
            try:
                tok = self.http.post(GOOGLE_TOKEN, data={
                    "code": code, "client_id": cfg.google_client_id, "client_secret": cfg.google_client_secret,
                    "redirect_uri": redirect_uri(request), "grant_type": "authorization_code"})
                tok.raise_for_status()
                info = self.http.get(GOOGLE_USERINFO, headers={"Authorization": f"Bearer {tok.json()['access_token']}"})
                info.raise_for_status()
                profile = info.json()
            except (httpx.HTTPError, KeyError, ValueError):
                return RedirectResponse("/login?error=google", status_code=302)
            sub, email = str(profile.get("sub", "")), (profile.get("email") or "").lower()
            if not sub:
                return RedirectResponse("/login?error=google", status_code=302)
            with self.db.session() as s:
                u = s.scalar(select(User).where(User.google_sub == sub))
                if not u and email and profile.get("email_verified"):
                    u = s.scalar(select(User).where(User.email == email))  # link existing email account
                    if u:
                        u.google_sub = sub
                if not u:
                    taken = email and s.scalar(select(User.id).where(User.email == email))
                    u = User(email=(email or None) if not taken else None,
                             name=(profile.get("name") or "")[:200], google_sub=sub)
                    s.add(u)
                s.flush()
                uid = u.id
            resp = RedirectResponse("/", status_code=302)
            resp.delete_cookie(STATE_COOKIE, path="/auth/google")
            self._start_session(resp, uid)
            return resp

        return r


_DUMMY_HASH = hash_password(secrets.token_hex(8))
