"""Background analysis runner + everything stored per user (history, cache, sharing, Q&A, comparisons).

Shared by the web server and the tray app. All state lives in the database, so the server can
restart without losing anything and each user only ever sees their own rows.
"""

from __future__ import annotations

import hashlib
import json
import os
import secrets
import threading
import time
import uuid
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Dict, List, Optional

from sqlalchemy import delete, func, select

from .compare import CompareAgent, dumps
from .config import settings
from .db import Analysis, CacheEntry, Comparison, Database, Question, make_database
from .llm import LLM, LLMError, make_llm
from .models import Clause
from .pipeline import PIPELINE_VERSION, Pipeline, PipelineError
from .qa import QAAgent
from .scoring import risk_score, topic_breakdown
from .segmenter import normalize


def is_demo() -> bool:
    return os.getenv("TERMSENSE_DEMO") == "1"


class LimitError(Exception):
    """User hit their daily allowance of LLM actions."""


class NotFound(Exception):
    pass


def doc_fingerprint(text: str) -> str:
    return hashlib.sha256(normalize(text).encode("utf-8")).hexdigest()


def _new_id() -> str:
    return uuid.uuid4().hex[:12]


class JobManager:
    def __init__(self, llm: Optional[LLM] = None, db: Optional[Database] = None,
                 history_dir: Optional[Path] = None, daily_limit: Optional[int] = None):
        self.llm = llm or make_llm()
        self.pipeline = Pipeline(self.llm)
        self.qa = QAAgent(self.llm)
        self.comparer = CompareAgent(self.llm)
        self.db = db or make_database()
        self.daily_limit = settings.daily_limit if daily_limit is None else daily_limit
        self._pool = ThreadPoolExecutor(max_workers=2)
        self.local_user_id = self.db.local_user().id
        self._import_json_history(history_dir or settings.data_dir / "history")

    # ------------------------------------------------------------------ helpers

    def model_key(self) -> str:
        llm = self.llm
        names = [getattr(llm, "model", ""), getattr(llm, "fast_model", "")]
        return ":".join([type(llm).__name__, *names, PIPELINE_VERSION])

    def usage_today(self, user_id: int) -> int:
        since = time.time() - 86_400
        with self.db.session() as s:
            a = s.scalar(select(func.count()).select_from(Analysis).where(
                Analysis.user_id == user_id, Analysis.created > since, Analysis.cached.is_(False)))
            q = s.scalar(select(func.count()).select_from(Question).where(
                Question.user_id == user_id, Question.created > since))
            c = s.scalar(select(func.count()).select_from(Comparison).where(
                Comparison.user_id == user_id, Comparison.created > since))
        return int(a or 0) + int(q or 0) + int(c or 0)

    def _check_limit(self, user_id: int) -> None:
        if self.daily_limit and self.usage_today(user_id) >= self.daily_limit:
            raise LimitError(f"Daily limit reached ({self.daily_limit} AI actions per 24 hours). "
                             "Cached results still work — try again later.")

    def _own(self, s, user_id: int, analysis_id: str) -> Analysis:
        a = s.get(Analysis, analysis_id)
        if not a or a.user_id != user_id:
            raise NotFound()
        return a

    # ------------------------------------------------------------------ analyses

    def submit(self, text: str, title: str, source: str, user_id: Optional[int] = None) -> Analysis:
        user_id = user_id or self.local_user_id
        title = (title or "Untitled").strip()[:200] or "Untitled"
        source = (source or "web")[:100]
        fp = doc_fingerprint(text)
        key = f"{fp}:{self.model_key()}"
        with self.db.session() as s:
            hit = s.get(CacheEntry, key)
            if hit:
                report = json.loads(hit.report_json)
                report.update(title=title, source=source)
                report["stats"] = {**report.get("stats", {}), "cached": True, "seconds": 0}
                a = Analysis(id=_new_id(), user_id=user_id, title=title, source=source, doc_hash=fp, cached=True)
                self._fill_done(a, report)
                s.add(a)
                return a
        self._check_limit(user_id)
        with self.db.session() as s:
            a = Analysis(id=_new_id(), user_id=user_id, title=title, source=source, doc_hash=fp)
            s.add(a)
        self._pool.submit(self._run, a.id, text, key)
        return a

    @staticmethod
    def _fill_done(a: Analysis, report: dict) -> None:
        report["score"] = risk_score(report.get("bullets", []))
        a.report_json = json.dumps(report, ensure_ascii=False)
        a.status, a.stage, a.progress = "done", "Done", 1.0
        a.service_name = (report.get("service_name") or "")[:300]
        a.overall_risk = report.get("overall_risk")
        a.score = report["score"]
        a.bullets_count = len(report.get("bullets", []))

    def _update(self, analysis_id: str, **fields) -> None:
        with self.db.session() as s:
            a = s.get(Analysis, analysis_id)
            if a:
                for k, v in fields.items():
                    setattr(a, k, v)

    def _run(self, analysis_id: str, text: str, cache_key: str) -> None:
        with self.db.session() as s:
            a = s.get(Analysis, analysis_id)
            title, source = a.title, a.source
        self._update(analysis_id, status="running")

        def progress(stage: str, pct: float) -> None:
            self._update(analysis_id, stage=stage[:300], progress=pct)

        try:
            report = self.pipeline.run(text, title=title, source=source, progress=progress).model_dump(mode="json")
            with self.db.session() as s:
                a = s.get(Analysis, analysis_id)
                if a is None:  # deleted while running
                    return
                self._fill_done(a, report)
                if not s.get(CacheEntry, cache_key):
                    s.add(CacheEntry(key=cache_key, report_json=a.report_json))
        except (PipelineError, LLMError) as e:
            self._update(analysis_id, status="error", error=str(e))
        except Exception as e:  # keep the server alive, surface the problem
            self._update(analysis_id, status="error", error=f"Unexpected error: {type(e).__name__}: {e}")

    def get(self, analysis_id: str, user_id: Optional[int] = None) -> Optional[Analysis]:
        with self.db.session() as s:
            a = s.get(Analysis, analysis_id)
            if not a or a.user_id != (user_id or self.local_user_id):
                return None
            return a

    def public(self, a: Analysis) -> dict:
        d = a.public()
        if a.status == "done":
            d["previous_id"] = self.previous_version(a)
        return d

    def history(self, user_id: Optional[int] = None, limit: int = 100, q: str = "") -> List[dict]:
        user_id = user_id or self.local_user_id
        with self.db.session() as s:
            stmt = select(Analysis).where(Analysis.user_id == user_id)
            if q:
                like = f"%{q.lower()}%"
                stmt = stmt.where(func.lower(Analysis.title).like(like) | func.lower(Analysis.service_name).like(like))
            rows = s.scalars(stmt.order_by(Analysis.created.desc()).limit(limit)).all()
            return [a.public(with_report=False) for a in rows]

    def delete(self, analysis_id: str, user_id: Optional[int] = None) -> None:
        with self.db.session() as s:
            a = self._own(s, user_id or self.local_user_id, analysis_id)
            s.execute(delete(Question).where(Question.analysis_id == a.id))
            s.delete(a)

    def previous_version(self, a: Analysis) -> Optional[str]:
        """Most recent earlier analysis of the same service with different text -> 'compare versions'."""
        name = (a.service_name or "").strip().lower()
        if not name or name in ("unknown", "demo"):
            return None
        with self.db.session() as s:
            prev = s.scalar(select(Analysis.id).where(
                Analysis.user_id == a.user_id, Analysis.id != a.id, Analysis.status == "done",
                func.lower(Analysis.service_name) == name, Analysis.doc_hash != a.doc_hash,
                Analysis.created < a.created).order_by(Analysis.created.desc()).limit(1))
        return prev

    # ------------------------------------------------------------------ sharing

    def set_shared(self, analysis_id: str, on: bool, user_id: Optional[int] = None) -> Optional[str]:
        with self.db.session() as s:
            a = self._own(s, user_id or self.local_user_id, analysis_id)
            if a.status != "done":
                raise NotFound()
            a.share_token = (a.share_token or secrets.token_urlsafe(16)) if on else None
            return a.share_token

    def get_shared(self, token: str) -> Optional[dict]:
        with self.db.session() as s:
            a = s.scalar(select(Analysis).where(Analysis.share_token == token))
            if not a or a.status != "done":
                return None
            d = a.public()
            d.pop("source", None)
            return d

    # ------------------------------------------------------------------ Q&A

    def ask(self, analysis_id: str, question: str, user_id: Optional[int] = None) -> dict:
        user_id = user_id or self.local_user_id
        question = question.strip()[:500]
        with self.db.session() as s:
            a = self._own(s, user_id, analysis_id)
            report = a.report
        if not report:
            raise NotFound()
        self._check_limit(user_id)
        clauses = [Clause(**c) for c in report.get("clauses", [])]
        answer = self.qa.run(question, clauses)
        with self.db.session() as s:
            q = Question(analysis_id=analysis_id, user_id=user_id, question=question,
                         answer_json=json.dumps(answer, ensure_ascii=False))
            s.add(q)
            s.flush()
            return q.public()

    def questions(self, analysis_id: str, user_id: Optional[int] = None) -> List[dict]:
        user_id = user_id or self.local_user_id
        with self.db.session() as s:
            self._own(s, user_id, analysis_id)
            rows = s.scalars(select(Question).where(Question.analysis_id == analysis_id)
                             .order_by(Question.created)).all()
            return [q.public() for q in rows]

    # ------------------------------------------------------------------ compare

    def compare(self, a_id: str, b_id: str, user_id: Optional[int] = None) -> Comparison:
        user_id = user_id or self.local_user_id
        with self.db.session() as s:
            ra, rb = self._own(s, user_id, a_id).report, self._own(s, user_id, b_id).report
        if not ra or not rb:
            raise NotFound()
        self._check_limit(user_id)
        with self.db.session() as s:
            c = Comparison(id=_new_id(), user_id=user_id, a_id=a_id, b_id=b_id)
            s.add(c)
        self._pool.submit(self._run_compare, c.id, ra, rb)
        return c

    def compare_texts(self, a_text: str, a_title: str, b_text: str, b_title: str,
                      user_id: Optional[int] = None) -> Comparison:
        """Compare two pasted documents: analyse both (cache first), then compare once both are done."""
        user_id = user_id or self.local_user_id
        if self.daily_limit:  # need room for every uncached analysis + the comparison, before starting any
            with self.db.session() as s:
                fresh = sum(1 for t in (a_text, b_text)
                            if not s.get(CacheEntry, f"{doc_fingerprint(t)}:{self.model_key()}"))
            if self.usage_today(user_id) + fresh + 1 > self.daily_limit:
                raise LimitError(f"Not enough AI actions left today: comparing pasted text needs {fresh + 1} "
                                 f"(daily limit {self.daily_limit}).")
        a = self.submit(a_text, a_title or "Old version", "paste", user_id)
        b = self.submit(b_text, b_title or "New version", "paste", user_id)
        with self.db.session() as s:
            c = Comparison(id=_new_id(), user_id=user_id, a_id=a.id, b_id=b.id, status="analysing")
            s.add(c)
        # wait on a plain thread: the pool runs the analyses, so blocking a pool worker could deadlock
        threading.Thread(target=self._compare_when_ready, args=(c.id, a.id, b.id), daemon=True).start()
        return c

    def _compare_when_ready(self, cid: str, a_id: str, b_id: str, timeout: float = 1800) -> None:
        deadline = time.time() + timeout
        while True:
            with self.db.session() as s:
                docs = [s.get(Analysis, a_id), s.get(Analysis, b_id)]
                states = [(d.status, d.error, d.report) if d else ("error", "Analysis was deleted", None)
                          for d in docs]
            failed = [(name, err) for name, (st, err, _) in zip(("old", "new"), states) if st == "error"]
            if failed:
                name, err = failed[0]
                self._update_comparison(cid, status="error", error=f"Analysing the {name} version failed: {err}")
                return
            if all(st == "done" for st, _, _ in states):
                self._update_comparison(cid, status="running")
                self._run_compare(cid, states[0][2], states[1][2])
                return
            if time.time() > deadline:
                self._update_comparison(cid, status="error", error="Timed out waiting for the analyses.")
                return
            time.sleep(0.5)

    def _update_comparison(self, cid: str, **fields) -> None:
        with self.db.session() as s:
            c = s.get(Comparison, cid)
            if c:
                for k, v in fields.items():
                    setattr(c, k, v)

    def _run_compare(self, cid: str, ra: dict, rb: dict) -> None:
        try:
            result = self.comparer.run(ra, rb)
            fields = {"status": "done", "result_json": dumps(result)}
        except LLMError as e:
            fields = {"status": "error", "error": str(e)}
        except Exception as e:
            fields = {"status": "error", "error": f"Unexpected error: {type(e).__name__}: {e}"}
        self._update_comparison(cid, **fields)

    def get_comparison(self, cid: str, user_id: Optional[int] = None) -> Optional[dict]:
        with self.db.session() as s:
            c = s.get(Comparison, cid)
            if not c or c.user_id != (user_id or self.local_user_id):
                return None
            d = c.public()
            for side in ("a", "b"):
                a = s.get(Analysis, d[f"{side}_id"])
                d[side] = a.public() if a and a.user_id == c.user_id else None
            return d

    # ------------------------------------------------------------------ insights

    def insights(self, user_id: Optional[int] = None) -> Dict:
        user_id = user_id or self.local_user_id
        with self.db.session() as s:
            rows = s.scalars(select(Analysis).where(Analysis.user_id == user_id, Analysis.status == "done")
                             .order_by(Analysis.created.desc())).all()
            reports = [(a, a.report or {}) for a in rows]
        red_topics: Counter = Counter()
        topics: Dict[str, Dict[str, int]] = {}
        for _, r in reports:
            for cat, row in topic_breakdown(r.get("bullets", [])).items():
                t = topics.setdefault(cat, {"red": 0, "yellow": 0, "green": 0})
                for k in t:
                    t[k] += row.get(k, 0)
                red_topics[cat] += row.get("red", 0)
        scores = [a.score for a, _ in reports if a.score is not None]
        return {
            "total": len(reports),
            "avg_score": round(sum(scores) / len(scores)) if scores else None,
            "by_risk": dict(Counter(a.overall_risk for a, _ in reports if a.overall_risk)),
            "topics": topics,
            "top_red_topics": red_topics.most_common(5),
            "riskiest": [a.public(with_report=False) for a, _ in sorted(reports, key=lambda x: -(x[0].score or 0))[:5]],
            "friendliest": [a.public(with_report=False) for a, _ in sorted(reports, key=lambda x: x[0].score or 0)[:5]],
            "usage_today": self.usage_today(user_id),
            "daily_limit": self.daily_limit,
        }

    # ------------------------------------------------------------------ legacy import

    def _import_json_history(self, folder: Path) -> None:
        """One-time import of the old data/history/*.json files into the database."""
        if not folder.is_dir():
            return
        files = list(folder.glob("*.json"))
        if not files:
            return
        with self.db.session() as s:
            for path in files:
                try:
                    d = json.loads(path.read_text(encoding="utf-8"))
                except (OSError, json.JSONDecodeError):
                    continue
                if not d.get("report") or s.get(Analysis, d.get("id", "")):
                    continue
                a = Analysis(id=d["id"], user_id=self.local_user_id, title=d.get("title", "Untitled")[:200],
                             source=d.get("source", "web")[:100], created=d.get("created", time.time()))
                self._fill_done(a, d["report"])
                s.add(a)
        # rename only after the session committed, so a failed import never hides the files
        done = folder.parent / "history-imported"
        try:
            folder.rename(done)
        except OSError:
            pass
