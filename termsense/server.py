"""HTTP API + web UI.

Desktop: binds to 127.0.0.1, accounts off (single local user).
Hosted (Render): TERMSENSE_HOST=0.0.0.0, TERMSENSE_AUTH=1, DATABASE_URL=postgres://...
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Optional

import httpx
from fastapi import Depends, FastAPI, File, Form, Header, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import __version__
from .auth import Auth, AuthConfig
from .config import settings
from .db import User
from .extractors import extract
from .jobs import JobManager, LimitError, NotFound, is_demo
from .models import CATEGORY_LABELS
from .scoring import to_markdown

WEB_DIR = Path(__file__).parent / "web"
SAMPLE = Path(__file__).resolve().parent.parent / "samples" / "sample_tos.txt"
MAX_UPLOAD_BYTES = 25 * 1024 * 1024
ID = re.compile(r"[a-f0-9]{12}")
LABELS = {c.value: label for c, label in CATEGORY_LABELS.items()}

CSP = ("default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; script-src 'self'; "
       "connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")


def require_client_header(x_termsense: Optional[str] = Header(default=None)) -> None:
    """A custom header forces browsers to send a CORS preflight, which ordinary websites fail.
    So only our own UI, the extension and local tools can change anything (no CSRF)."""
    if x_termsense != "1":
        raise HTTPException(status_code=403, detail="Missing X-TermSense header")


class JobRequest(BaseModel):
    text: str = Field(max_length=1_000_000)
    title: str = Field("Untitled", max_length=500)
    source: str = Field("web", max_length=100)


class ShareRequest(BaseModel):
    on: bool = True


class QuestionRequest(BaseModel):
    question: str = Field(min_length=3, max_length=500)


class CompareRequest(BaseModel):
    a_id: str
    b_id: str


class CompareTextRequest(BaseModel):
    a_text: str = Field(min_length=50, max_length=1_000_000)
    b_text: str = Field(min_length=50, max_length=1_000_000)
    a_title: str = Field("Old version", max_length=200)
    b_title: str = Field("New version", max_length=200)


def default_auth_config() -> AuthConfig:
    return AuthConfig(enabled=settings.auth_enabled, public_url=settings.public_url,
                      google_client_id=settings.google_client_id, google_client_secret=settings.google_client_secret)


def create_app(manager: Optional[JobManager] = None, auth_config: Optional[AuthConfig] = None,
               http: Optional[httpx.Client] = None) -> FastAPI:
    app = FastAPI(title="TermSense", version=__version__)
    mgr = manager or JobManager()
    auth = Auth(mgr.db, auth_config or default_auth_config(), http=http)
    app.state.manager, app.state.auth = mgr, auth
    user_dep = auth.current_user

    app.add_middleware(
        CORSMiddleware,
        allow_origin_regex=r"^(chrome|moz)-extension://[a-z0-9\-]+$",
        allow_methods=["GET", "POST", "DELETE"],
        allow_headers=["Content-Type", "X-TermSense", "Authorization"],
    )

    @app.middleware("http")
    async def security_headers(request: Request, call_next):
        resp = await call_next(request)
        resp.headers.setdefault("X-Content-Type-Options", "nosniff")
        resp.headers.setdefault("Referrer-Policy", "same-origin")
        resp.headers.setdefault("X-Frame-Options", "DENY")
        if resp.headers.get("content-type", "").startswith("text/html"):
            resp.headers.setdefault("Content-Security-Policy", CSP)
        if auth.config.secure_cookies:
            resp.headers.setdefault("Strict-Transport-Security", "max-age=31536000")
        return resp

    def check_id(i: str) -> str:
        if not ID.fullmatch(i):
            raise HTTPException(404, "Not found")
        return i

    def submit(text: str, title: str, source: str, user: User) -> dict:
        try:
            a = mgr.submit(text, title, source, user_id=user.id)
        except LimitError as e:
            raise HTTPException(429, str(e))
        return {"id": a.id, "cached": a.cached}

    # ------------------------------------------------------------- pages

    app.mount("/static", StaticFiles(directory=WEB_DIR / "static"), name="static")

    @app.get("/", include_in_schema=False)
    @app.get("/r/{rid}", include_in_schema=False)
    @app.get("/s/{token}", include_in_schema=False)
    @app.get("/compare", include_in_schema=False)
    @app.get("/compare/{cid}", include_in_schema=False)
    @app.get("/dashboard", include_in_schema=False)
    @app.get("/account", include_in_schema=False)
    @app.get("/login", include_in_schema=False)
    @app.get("/signup", include_in_schema=False)
    def page(rid: str = "", token: str = "", cid: str = ""):
        return FileResponse(WEB_DIR / "index.html", headers={"Cache-Control": "no-cache"})

    # ------------------------------------------------------------- misc

    @app.get("/api/health")
    def health():
        return {"ok": True, "version": __version__, "demo": is_demo(), "provider": settings.provider.label,
                "model": settings.model, "auth_enabled": auth.config.enabled,
                "google_enabled": auth.config.google_enabled, "daily_limit": mgr.daily_limit}

    @app.get("/api/sample/compare")
    def sample_compare():
        old, new = SAMPLE.parent / "compare_old.txt", SAMPLE.parent / "compare_new.txt"
        if not (old.is_file() and new.is_file()):
            raise HTTPException(404, "No example available")
        return {"a": {"title": "PixelVault (old terms)", "text": old.read_text(encoding="utf-8")},
                "b": {"title": "PixelVault (new terms)", "text": new.read_text(encoding="utf-8")}}

    @app.get("/api/sample")
    def sample():
        if not SAMPLE.exists():
            raise HTTPException(404, "No sample available")
        return {"title": "Sample: Streamly Terms of Service", "text": SAMPLE.read_text(encoding="utf-8")}

    app.include_router(auth.router(require_client_header))

    # ------------------------------------------------------------- analyses

    @app.post("/api/jobs", dependencies=[Depends(require_client_header)])
    def create_job(req: JobRequest, user: User = Depends(user_dep)):
        return submit(req.text, req.title, req.source, user)

    @app.post("/api/jobs/file", dependencies=[Depends(require_client_header)])
    async def create_job_from_file(file: UploadFile = File(...), source: str = Form("upload"),
                                   user: User = Depends(user_dep)):
        data = await file.read(MAX_UPLOAD_BYTES + 1)
        if len(data) > MAX_UPLOAD_BYTES:
            raise HTTPException(413, "File too large (25 MB max)")
        try:
            text = extract(file.filename or "upload.txt", data)
        except ValueError as e:
            raise HTTPException(415, str(e))
        except Exception as e:
            raise HTTPException(422, f"Could not read file: {e}")
        return submit(text, file.filename or "Uploaded file", source[:100], user)

    @app.get("/api/jobs/{job_id}")
    def get_job(job_id: str, user: User = Depends(user_dep)):
        a = mgr.get(check_id(job_id), user.id)
        if not a:
            raise HTTPException(404, "Not found")
        return mgr.public(a)

    @app.get("/api/history")
    def history(q: str = "", limit: int = 100, user: User = Depends(user_dep)):
        return mgr.history(user.id, limit=max(1, min(limit, 500)), q=q[:100])

    @app.delete("/api/analyses/{aid}", dependencies=[Depends(require_client_header)])
    def delete_analysis(aid: str, user: User = Depends(user_dep)):
        try:
            mgr.delete(check_id(aid), user.id)
        except NotFound:
            raise HTTPException(404, "Not found")
        return {"ok": True}

    @app.post("/api/analyses/{aid}/share", dependencies=[Depends(require_client_header)])
    def share(aid: str, req: ShareRequest, request: Request, user: User = Depends(user_dep)):
        try:
            token = mgr.set_shared(check_id(aid), req.on, user.id)
        except NotFound:
            raise HTTPException(404, "Not found")
        base = auth.config.public_url or str(request.base_url).rstrip("/")
        return {"token": token, "url": f"{base}/s/{token}" if token else None}

    @app.get("/api/shared/{token}")
    def shared(token: str):
        d = mgr.get_shared(token[:64])
        if not d:
            raise HTTPException(404, "This shared link doesn't exist or was turned off.")
        return d

    @app.get("/api/analyses/{aid}/export.md")
    def export_md(aid: str, user: User = Depends(user_dep)):
        a = mgr.get(check_id(aid), user.id)
        if not a or not a.report:
            raise HTTPException(404, "Not found")
        name = re.sub(r"[^A-Za-z0-9._-]+", "-", (a.service_name or a.title))[:60].strip("-") or "terms"
        return PlainTextResponse(to_markdown(a.report, LABELS), media_type="text/markdown; charset=utf-8",
                                 headers={"Content-Disposition": f'attachment; filename="{name}-termsense.md"'})

    # ------------------------------------------------------------- Q&A

    @app.get("/api/analyses/{aid}/questions")
    def list_questions(aid: str, user: User = Depends(user_dep)):
        try:
            return mgr.questions(check_id(aid), user.id)
        except NotFound:
            raise HTTPException(404, "Not found")

    @app.post("/api/analyses/{aid}/questions", dependencies=[Depends(require_client_header)])
    def ask(aid: str, req: QuestionRequest, user: User = Depends(user_dep)):
        from .llm import LLMError

        try:
            return mgr.ask(check_id(aid), req.question, user.id)
        except NotFound:
            raise HTTPException(404, "Not found")
        except LimitError as e:
            raise HTTPException(429, str(e))
        except LLMError as e:
            raise HTTPException(502, str(e))

    # ------------------------------------------------------------- compare

    @app.post("/api/compare", dependencies=[Depends(require_client_header)])
    def compare(req: CompareRequest, user: User = Depends(user_dep)):
        if req.a_id == req.b_id:
            raise HTTPException(422, "Pick two different analyses.")
        try:
            c = mgr.compare(check_id(req.a_id), check_id(req.b_id), user.id)
        except NotFound:
            raise HTTPException(404, "Not found")
        except LimitError as e:
            raise HTTPException(429, str(e))
        return {"id": c.id}

    @app.post("/api/compare/text", dependencies=[Depends(require_client_header)])
    def compare_text(req: CompareTextRequest, user: User = Depends(user_dep)):
        if req.a_text.strip() == req.b_text.strip():
            raise HTTPException(422, "Both texts are identical — paste two different versions.")
        try:
            c = mgr.compare_texts(req.a_text, req.a_title.strip(), req.b_text, req.b_title.strip(), user.id)
        except LimitError as e:
            raise HTTPException(429, str(e))
        return {"id": c.id}

    @app.get("/api/compare/{cid}")
    def get_compare(cid: str, user: User = Depends(user_dep)):
        d = mgr.get_comparison(check_id(cid), user.id)
        if not d:
            raise HTTPException(404, "Not found")
        return d

    # ------------------------------------------------------------- insights

    @app.get("/api/insights")
    def insights(user: User = Depends(user_dep)):
        return mgr.insights(user.id)

    return app


def run(manager: Optional[JobManager] = None, port: Optional[int] = None,
        auth_config: Optional[AuthConfig] = None) -> None:
    import uvicorn

    uvicorn.run(create_app(manager, auth_config=auth_config), host=settings.host, port=port or settings.port, log_level="warning",
                proxy_headers=True, forwarded_allow_ips="*")


if __name__ == "__main__":
    import argparse
    import os

    ap = argparse.ArgumentParser(description="TermSense server (web UI + API)")
    ap.add_argument("--demo", action="store_true", help="offline keyword rules instead of an LLM")
    ap.add_argument("--port", type=int, default=settings.port)
    ap.add_argument("--data", help="folder for the local database (default: termsense/data)")
    ap.add_argument("--auth", action="store_true", help="turn accounts on (same as TERMSENSE_AUTH=1)")
    args = ap.parse_args()
    if args.demo:
        os.environ["TERMSENSE_DEMO"] = "1"
    db = None
    if args.data:
        from .db import Database

        Path(args.data).mkdir(parents=True, exist_ok=True)
        db = Database(f"sqlite:///{(Path(args.data) / 'termsense.db').as_posix()}")
    mgr = JobManager(db=db, history_dir=Path(args.data) / "history" if args.data else None)
    cfg = default_auth_config()
    if args.auth:
        cfg.enabled = True
    print(f"TermSense running at http://{settings.host}:{args.port}" + ("  (accounts ON)" if cfg.enabled else ""))
    run(mgr, args.port, cfg)
