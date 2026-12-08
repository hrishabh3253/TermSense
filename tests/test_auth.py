"""Accounts: sign-up/login/logout, isolation between users, API tokens, Google OAuth (mocked Google)."""

import json
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
from fastapi.testclient import TestClient

from termsense.auth import AuthConfig, hash_password, verify_password
from termsense.db import Database
from termsense.fake_llm import FakeLLM
from termsense.jobs import JobManager
from termsense.server import create_app

SAMPLE = (Path(__file__).parent.parent / "samples" / "sample_tos.txt").read_text(encoding="utf-8")
H = {"X-TermSense": "1"}


def google_mock():
    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.host == "oauth2.googleapis.com":
            assert parse_qs(req.content.decode())["code"] == ["good-code"]
            return httpx.Response(200, json={"access_token": "at", "id_token": "x"})
        if req.url.host == "openidconnect.googleapis.com":
            assert req.headers["authorization"] == "Bearer at"
            return httpx.Response(200, json={"sub": "g-123", "email": "Ann@Example.com", "email_verified": True,
                                             "name": "Ann"})
        return httpx.Response(404)
    return httpx.Client(transport=httpx.MockTransport(handler))


@pytest.fixture
def app(tmp_path):
    db = Database(f"sqlite:///{(tmp_path / 't.db').as_posix()}")
    mgr = JobManager(llm=FakeLLM(), db=db, history_dir=tmp_path / "none")
    cfg = AuthConfig(enabled=True, public_url="https://ts.example", google_client_id="cid", google_client_secret="sec")
    return create_app(mgr, auth_config=cfg, http=google_mock())


def new_client(app):
    return TestClient(app, base_url="https://ts.example")


def signup(c, email="ann@example.com", password="correct horse", name="Ann"):
    return c.post("/api/auth/signup", json={"email": email, "password": password, "name": name}, headers=H)


def test_password_hashing():
    h = hash_password("s3cret-pass")
    assert h.startswith("scrypt$") and "s3cret" not in h
    assert verify_password("s3cret-pass", h) and not verify_password("wrong", h)
    assert hash_password("same") != hash_password("same")  # salted


def test_api_requires_login(app):
    c = new_client(app)
    assert c.get("/api/history").status_code == 401
    assert c.post("/api/jobs", json={"text": SAMPLE}, headers=H).status_code == 401
    me = c.get("/api/auth/me").json()
    assert me["auth_enabled"] and me["google_enabled"] and me["user"] is None


def test_signup_login_logout(app):
    c = new_client(app)
    r = signup(c)
    assert r.status_code == 200 and r.json()["user"]["email"] == "ann@example.com"
    cookie = r.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=lax" in cookie and "secure" in cookie
    assert c.get("/api/auth/me").json()["user"]["name"] == "Ann"
    assert c.get("/api/history").status_code == 200
    c.post("/api/auth/logout", headers=H)
    assert c.get("/api/history").status_code == 401
    assert c.post("/api/auth/login", json={"email": "ANN@example.com", "password": "correct horse"}, headers=H).status_code == 200
    assert c.get("/api/history").status_code == 200


def test_signup_validation(app):
    c = new_client(app)
    assert signup(c, email="not-an-email").status_code == 422
    assert signup(c, password="short").status_code == 422
    assert signup(c).status_code == 200
    assert signup(new_client(app)).status_code == 409


def test_wrong_password_and_lockout(app):
    signup(new_client(app))
    c = new_client(app)
    for _ in range(8):
        assert c.post("/api/auth/login", json={"email": "ann@example.com", "password": "nope-nope"}, headers=H).status_code == 401
    r = c.post("/api/auth/login", json={"email": "ann@example.com", "password": "correct horse"}, headers=H)
    assert r.status_code == 429


def test_login_needs_client_header(app):
    signup(new_client(app))
    r = new_client(app).post("/api/auth/login", json={"email": "ann@example.com", "password": "correct horse"})
    assert r.status_code == 403


def test_users_cannot_see_each_other(app):
    ann, bob = new_client(app), new_client(app)
    signup(ann)
    signup(bob, email="bob@example.com")
    jid = ann.post("/api/jobs", json={"text": SAMPLE, "title": "Ann's"}, headers=H).json()["id"]
    assert ann.get(f"/api/jobs/{jid}").status_code == 200
    assert bob.get(f"/api/jobs/{jid}").status_code == 404
    assert bob.get("/api/history").json() == []
    assert bob.delete(f"/api/analyses/{jid}", headers=H).status_code == 404
    assert bob.post(f"/api/analyses/{jid}/share", json={"on": True}, headers=H).status_code == 404
    assert bob.get(f"/api/analyses/{jid}/export.md").status_code == 404


def test_api_token_for_extension(app):
    c = new_client(app)
    signup(c)
    tok = c.post("/api/tokens", json={"name": "Chrome"}, headers=H).json()
    assert tok["token"].startswith("ts_")
    assert "token" not in c.get("/api/tokens").json()[0]  # never shown again
    ext = new_client(app)  # no cookie, bearer only
    auth = {**H, "Authorization": f"Bearer {tok['token']}"}
    assert ext.post("/api/jobs", json={"text": SAMPLE, "title": "via ext"}, headers=auth).status_code == 200
    assert ext.get("/api/history", headers={"Authorization": "Bearer ts_wrong"}).status_code == 401
    c.delete(f"/api/tokens/{tok['id']}", headers=H)
    assert ext.get("/api/history", headers=auth).status_code == 401


def test_google_sign_in_flow_and_linking(app):
    signup(new_client(app))  # existing password account with same email gets linked
    c = new_client(app)
    r = c.get("/auth/google/login", follow_redirects=False)
    assert r.status_code == 302
    q = parse_qs(urlparse(r.headers["location"]).query)
    assert q["redirect_uri"] == ["https://ts.example/auth/google/callback"] and q["client_id"] == ["cid"]
    state = q["state"][0]
    bad = c.get(f"/auth/google/callback?code=good-code&state=forged", follow_redirects=False)
    assert bad.headers["location"].startswith("/login?error")
    ok = c.get(f"/auth/google/callback?code=good-code&state={state}", follow_redirects=False)
    assert ok.status_code == 302 and ok.headers["location"] == "/"
    me = c.get("/api/auth/me").json()["user"]
    assert me["email"] == "ann@example.com" and me["google"] and me["has_password"]


def test_delete_account_removes_data(app):
    c = new_client(app)
    signup(c)
    c.post("/api/jobs", json={"text": SAMPLE, "title": "x"}, headers=H)
    assert c.delete("/api/auth/account", headers=H).status_code == 200
    assert c.get("/api/history").status_code == 401
    c2 = new_client(app)
    assert c2.post("/api/auth/login", json={"email": "ann@example.com", "password": "correct horse"}, headers=H).status_code == 401


def test_change_password(app):
    c = new_client(app)
    signup(c)
    assert c.post("/api/auth/password", json={"current": "bad-bad-bad", "new": "new password"}, headers=H).status_code == 403
    assert c.post("/api/auth/password", json={"current": "correct horse", "new": "new password"}, headers=H).status_code == 200
    assert new_client(app).post("/api/auth/login", json={"email": "ann@example.com", "password": "new password"}, headers=H).status_code == 200


def test_local_mode_needs_no_login(tmp_path):
    db = Database(f"sqlite:///{(tmp_path / 't.db').as_posix()}")
    c = TestClient(create_app(JobManager(llm=FakeLLM(), db=db, history_dir=tmp_path / "none"),
                              auth_config=AuthConfig(enabled=False)))
    assert c.get("/api/history").status_code == 200
    assert c.get("/api/auth/me").json()["user"]["name"] == "You"
    assert signup(c).status_code == 400
