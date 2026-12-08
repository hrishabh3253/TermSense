"""Orchestrator: runs the agents in order and reports progress."""

from __future__ import annotations

import time
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from typing import Callable, Dict, List, Optional

from .agents import ClassifierAgent, RiskAnalystAgent, SimplifierAgent, VerifierAgent
from .config import settings
from .llm import LLM, make_llm
from .models import Category, Clause, ClauseTag, Report, Severity
from .segmenter import chunk_clauses, segment

ProgressFn = Callable[[str, float], None]

_SEVERITY_ORDER = {Severity.red: 0, Severity.yellow: 1, Severity.green: 2}


# Bump when prompts or agents change, so cached reports from older logic are not reused.
PIPELINE_VERSION = "p3"


class PipelineError(RuntimeError):
    pass


class Pipeline:
    def __init__(self, llm: Optional[LLM] = None):
        self.llm = llm or make_llm()
        self.classifier = ClassifierAgent(self.llm)
        self.risk = RiskAnalystAgent(self.llm)
        self.simplifier = SimplifierAgent(self.llm)
        self.verifier = VerifierAgent(self.llm)

    def run(self, text: str, *, title: str = "Untitled", source: str = "manual",
            progress: Optional[ProgressFn] = None) -> Report:
        say = progress or (lambda stage, pct: None)
        t0 = time.time()

        text = (text or "").strip()
        if len(text) < 200:
            raise PipelineError("Not enough text to analyse (need at least a few sentences).")
        if len(text) > settings.max_input_chars:
            raise PipelineError(f"Document too large ({len(text):,} chars, limit {settings.max_input_chars:,}).")

        # 1. Segmenter
        say("Splitting the document into clauses", 0.05)
        clauses = segment(text)
        if not clauses:
            raise PipelineError("Could not find any clauses in the text.")

        # 2. Classifier, chunks in parallel
        chunks = chunk_clauses(clauses, settings.chunk_chars)
        say(f"Classifier agent: tagging {len(clauses)} clauses in {len(chunks)} batch(es)", 0.15)
        tags: Dict[str, ClauseTag] = {}
        with ThreadPoolExecutor(max_workers=settings.max_workers) as pool:
            for out in pool.map(self.classifier.run, chunks):
                for tag in out.tags:
                    tags[tag.clause_id] = tag

        grouped = self._group(clauses, tags)
        n_important = len({c.id for cs in grouped.values() for c in cs})
        if not grouped:
            raise PipelineError("No meaningful clauses found — is this really a terms/policy document?")

        # 3. Risk analyst
        say(f"Risk analyst agent: reviewing {n_important} important clauses", 0.40)
        risk = self.risk.run(grouped)

        # 4. Simplifier
        say(f"Simplifier agent: rewriting {len(risk.findings)} findings in plain language", 0.65)
        simple = self.simplifier.run(risk)

        # 5. Verifier
        say("Verifier agent: checking every bullet against the original text", 0.80)
        bullets, vstats = self.verifier.run(simple.bullets, clauses)
        bullets.sort(key=lambda b: _SEVERITY_ORDER[b.severity])

        overall = simple.overall_risk
        if bullets and not any(b.severity == Severity.red for b in bullets) and overall == Severity.red:
            overall = Severity.yellow  # the red flags that justified it were removed by the verifier

        say("Done", 1.0)
        return Report(
            title=title,
            source=source,
            document_type=risk.document_type,
            service_name=risk.service_name,
            tldr=simple.tldr,
            overall_risk=overall,
            bullets=bullets,
            clauses=clauses,
            stats={
                "characters": len(text),
                "clauses": len(clauses),
                "important_clauses": n_important,
                "findings": len(risk.findings),
                "bullets": len(bullets),
                **vstats,
                "seconds": round(time.time() - t0, 1),
            },
        )

    @staticmethod
    def _group(clauses: List[Clause], tags: Dict[str, ClauseTag]) -> "OrderedDict[Category, List[Clause]]":
        grouped: "OrderedDict[Category, List[Clause]]" = OrderedDict()
        for c in clauses:
            tag = tags.get(c.id)
            # A clause the classifier skipped is kept (as "other") rather than silently lost.
            if tag is None:
                cats, important = [Category.other], True
            else:
                cats, important = tag.categories or [Category.other], tag.important
            if not important:
                continue
            grouped.setdefault(cats[0], []).append(c)
        return grouped
