"""Database models (SQLAlchemy 2). SQLite locally, Postgres (or anything SQLAlchemy speaks) when hosted."""

from __future__ import annotations

import json
import time
from contextlib import contextmanager
from typing import Iterator, Optional

from sqlalchemy import (Boolean, Float, ForeignKey, Integer, String, Text, create_engine, event, select)
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, sessionmaker


class Base(DeclarativeBase):
    pass


def now() -> float:
    return time.time()


class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    email: Mapped[Optional[str]] = mapped_column(String(320), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(200), default="")
    password_hash: Mapped[Optional[str]] = mapped_column(String(300))
    google_sub: Mapped[Optional[str]] = mapped_column(String(100), unique=True, index=True)
    created: Mapped[float] = mapped_column(Float, default=now)

    def public(self) -> dict:
        return {"id": self.id, "email": self.email, "name": self.name or (self.email or "").split("@")[0],
                "has_password": bool(self.password_hash), "google": bool(self.google_sub), "created": self.created}


class AuthSession(Base):
    __tablename__ = "sessions"
    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    created: Mapped[float] = mapped_column(Float, default=now)
    expires: Mapped[float] = mapped_column(Float)


class ApiToken(Base):
    __tablename__ = "api_tokens"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(100))
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    prefix: Mapped[str] = mapped_column(String(16))
    created: Mapped[float] = mapped_column(Float, default=now)
    last_used: Mapped[Optional[float]] = mapped_column(Float)

    def public(self) -> dict:
        return {"id": self.id, "name": self.name, "prefix": self.prefix, "created": self.created, "last_used": self.last_used}


class Analysis(Base):
    __tablename__ = "analyses"
    id: Mapped[str] = mapped_column(String(12), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    title: Mapped[str] = mapped_column(String(300))
    source: Mapped[str] = mapped_column(String(100))
    status: Mapped[str] = mapped_column(String(20), default="queued")  # queued | running | done | error
    stage: Mapped[str] = mapped_column(String(300), default="Waiting to start")
    progress: Mapped[float] = mapped_column(Float, default=0.0)
    error: Mapped[Optional[str]] = mapped_column(Text)
    report_json: Mapped[Optional[str]] = mapped_column(Text)
    doc_hash: Mapped[str] = mapped_column(String(64), index=True, default="")
    service_name: Mapped[str] = mapped_column(String(300), default="")
    overall_risk: Mapped[Optional[str]] = mapped_column(String(10))
    score: Mapped[Optional[int]] = mapped_column(Integer)
    bullets_count: Mapped[int] = mapped_column(Integer, default=0)
    cached: Mapped[bool] = mapped_column(Boolean, default=False)
    share_token: Mapped[Optional[str]] = mapped_column(String(64), unique=True, index=True)
    created: Mapped[float] = mapped_column(Float, default=now, index=True)

    @property
    def report(self) -> Optional[dict]:
        return json.loads(self.report_json) if self.report_json else None

    def public(self, with_report: bool = True) -> dict:
        d = {"id": self.id, "title": self.title, "source": self.source, "status": self.status, "stage": self.stage,
             "progress": self.progress, "error": self.error, "created": self.created, "cached": self.cached,
             "service_name": self.service_name, "overall_risk": self.overall_risk, "score": self.score,
             "bullets": self.bullets_count, "shared": bool(self.share_token)}
        if with_report:
            d["report"] = self.report
        return d


class CacheEntry(Base):
    """Finished reports keyed by document fingerprint + model, so repeats are instant and free."""
    __tablename__ = "report_cache"
    key: Mapped[str] = mapped_column(String(300), primary_key=True)
    report_json: Mapped[str] = mapped_column(Text)
    created: Mapped[float] = mapped_column(Float, default=now)


class Question(Base):
    __tablename__ = "questions"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    analysis_id: Mapped[str] = mapped_column(ForeignKey("analyses.id", ondelete="CASCADE"), index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    question: Mapped[str] = mapped_column(Text)
    answer_json: Mapped[str] = mapped_column(Text)
    created: Mapped[float] = mapped_column(Float, default=now, index=True)

    def public(self) -> dict:
        return {"id": self.id, "question": self.question, "answer": json.loads(self.answer_json), "created": self.created}


class Comparison(Base):
    __tablename__ = "comparisons"
    id: Mapped[str] = mapped_column(String(12), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    a_id: Mapped[str] = mapped_column(String(12))
    b_id: Mapped[str] = mapped_column(String(12))
    status: Mapped[str] = mapped_column(String(20), default="running")
    error: Mapped[Optional[str]] = mapped_column(Text)
    result_json: Mapped[Optional[str]] = mapped_column(Text)
    created: Mapped[float] = mapped_column(Float, default=now, index=True)

    def public(self) -> dict:
        return {"id": self.id, "a_id": self.a_id, "b_id": self.b_id, "status": self.status, "error": self.error,
                "result": json.loads(self.result_json) if self.result_json else None, "created": self.created}


LOCAL_EMAIL = "local@termsense"


class Database:
    def __init__(self, url: str):
        kwargs: dict = {"pool_pre_ping": True}
        if url.startswith("sqlite"):
            kwargs["connect_args"] = {"check_same_thread": False}
        self.engine = create_engine(url, **kwargs)
        if url.startswith("sqlite"):
            @event.listens_for(self.engine, "connect")
            def _fk_on(dbapi_conn, _):  # enforce ON DELETE CASCADE in SQLite
                cur = dbapi_conn.cursor()
                cur.execute("PRAGMA foreign_keys=ON")
                cur.execute("PRAGMA journal_mode=WAL")
                cur.close()
        Base.metadata.create_all(self.engine)
        self._factory = sessionmaker(self.engine, expire_on_commit=False)

    @contextmanager
    def session(self) -> Iterator[Session]:
        s = self._factory()
        try:
            yield s
            s.commit()
        except Exception:
            s.rollback()
            raise
        finally:
            s.close()

    def local_user(self) -> User:
        """The single implicit user of the desktop app (when accounts are off)."""
        with self.session() as s:
            u = s.scalar(select(User).where(User.email == LOCAL_EMAIL))
            if not u:
                u = User(email=LOCAL_EMAIL, name="You")
                s.add(u)
                s.flush()
            return u


def make_database(url: Optional[str] = None) -> Database:
    from .config import settings

    if not url:
        settings.data_dir.mkdir(parents=True, exist_ok=True)
        url = settings.db_url()
    return Database(url)
