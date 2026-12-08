"""Keyword-based stand-in for a real LLM. Used by the tests and by demo mode (TERMSENSE_DEMO=1).

It is NOT a real analysis — it only exists so the whole app can run offline and for free.
"""

from __future__ import annotations

import re
from typing import List

from .models import (
    AnswerOutput,
    Bullet,
    Change,
    CompareOutput,
    BulletCheck,
    Category,
    ClassifierOutput,
    ClauseTag,
    Finding,
    RiskOutput,
    Severity,
    SimplifierOutput,
    VerifierOutput,
)

# keyword -> (category, severity, plain-language bullet)
RULES = [
    (r"automatically renew|auto-?renew", Category.payments_renewal, Severity.red,
     "Your subscription renews and charges you automatically unless you cancel in time."),
    (r"non-refundable|no refunds?", Category.cancellation_refunds, Severity.red,
     "You won't get your money back, even for time you didn't use."),
    (r"change (subscription )?prices|price change", Category.payments_renewal, Severity.yellow,
     "They can raise the price, and using the service counts as agreeing to it."),
    (r"irrevocable|perpetual", Category.content_license, Severity.red,
     "They can use, change and share what you post, forever, without paying you."),
    (r"\bsell\b", Category.data_sharing, Severity.red, "Some of your data may be sold to other companies."),
    (r"advertising partners|share your personal", Category.data_sharing, Severity.yellow,
     "Your personal information can be shared with advertisers and other companies."),
    (r"location|device identifiers|listening history|we collect", Category.data_collection, Severity.yellow,
     "They collect a lot about you, including your device, rough location and activity."),
    (r"arbitration", Category.dispute_resolution, Severity.red,
     "You can't take them to court; disputes go to a private arbitrator instead."),
    (r"class action", Category.dispute_resolution, Severity.red,
     "You give up the right to join a group lawsuit against them."),
    (r"opt out", Category.dispute_resolution, Severity.green,
     "You can opt out of the arbitration rule if you act quickly."),
    (r"terminate your account|suspend", Category.account_termination, Severity.red,
     "They can close your account at any time, for any reason, without warning."),
    (r"as is|liability", Category.liability_warranty, Severity.yellow,
     "If something goes wrong, they accept very little responsibility."),
    (r"modify these terms|effective immediately", Category.terms_changes, Severity.red,
     "They can change these rules at any time, and the changes apply immediately."),
    (r"retain ownership|you own", Category.content_license, Severity.green, "You still own what you post."),
    (r"delete your account", Category.account_termination, Severity.green, "You can delete your account whenever you want."),
    (r"at least 1[38] years", Category.age_restrictions, Severity.yellow, "There is a minimum age to use the service."),
    (r"free trial", Category.payments_renewal, Severity.red,
     "Free trials turn into paid plans automatically, without another warning."),
]

_CLAUSE_RE = re.compile(r"\[(C\d+)\] (.*?)(?=\n\n\[C\d+\] |\n\n## |\Z)", re.S)
_SENT_RE = re.compile(r"(?<=[.!?])\s+")


def _sentence_with(text: str, pattern: str) -> str:
    for s in _SENT_RE.split(text):
        if re.search(pattern, s, re.I):
            return s.strip()
    return text[:200]


class FakeLLM:
    def __init__(self) -> None:
        self.calls: List[str] = []

    def structured(self, *, system, content, schema, fast=False, effort="medium", max_tokens=16000):
        self.calls.append(schema.__name__)
        if schema is ClassifierOutput:
            tags = []
            for cid, text in _CLAUSE_RE.findall(content):
                cats = [cat for pat, cat, _, _ in RULES if re.search(pat, text, re.I)]
                tags.append(ClauseTag(clause_id=cid, categories=cats or [Category.other], important=bool(cats)))
            return ClassifierOutput(tags=tags)

        if schema is RiskOutput:
            findings, seen = [], set()
            for cid, text in _CLAUSE_RE.findall(content):
                for pat, cat, sev, plain in RULES:
                    if re.search(pat, text, re.I) and plain not in seen:
                        seen.add(plain)
                        findings.append(Finding(category=cat, severity=sev, title=plain, explanation=plain,
                                                clause_ids=[cid], quote=_sentence_with(text, pat)))
            return RiskOutput(findings=findings, document_type="Terms of Service (demo mode)",
                              service_name=_guess_name(content))

        if schema is SimplifierOutput:
            import json

            data = json.loads(content)
            bullets = [Bullet(severity=f["severity"], category=f["category"], text=f["title"],
                              clause_ids=f["clause_ids"], quote=f["quote"]) for f in data["findings"]]
            reds = sum(b.severity == Severity.red for b in bullets)
            return SimplifierOutput(
                tldr=f"Demo-mode summary: {len(bullets)} points found, {reds} of them red flags.",
                overall_risk=Severity.red if reds else Severity.yellow,
                bullets=bullets,
            )

        if schema is VerifierOutput:
            n = len(re.findall(r"### Bullet \d+", content))
            texts = re.findall(r"### Bullet \d+\n(.*)", content)
            return VerifierOutput(checks=[BulletCheck(index=i, supported=True, corrected_text=texts[i])
                                          for i in range(n)])

        if schema is AnswerOutput:
            # Answer with the first retrieved clause's first sentence that shares a word with the question.
            question = content.split("\n", 1)[0].lower()
            words = {w for w in re.findall(r"[a-z]{4,}", question)}
            for cid, text in _CLAUSE_RE.findall(content):
                for sent in re.split(r"(?<=[.!?])\s+", text):
                    sent_words = re.findall(r"[a-z]{4,}", sent.lower())
                    if any(sw.startswith(w) or w in sw for w in words - {"question"} for sw in sent_words):
                        return AnswerOutput(answerable=True, answer=f"Demo answer: the terms say \"{sent.strip()}\"",
                                            clause_ids=[cid], quotes=[sent.strip()])
            return AnswerOutput(answerable=False, answer="Demo mode: these terms don't seem to cover that.")

        if schema is CompareOutput:
            changes = []
            for block in re.findall(r"### (CHANGED|ADDED in B|REMOVED from A)\n(.*?)(?=\n\n### |\Z)", content, re.S):
                kind, body = block
                a = re.search(r"^A \[C\d+\]: (.*)$", body, re.M)
                b = re.search(r"^B \[C\d+\]: (.*)$", body, re.M)
                qa = _first_sentence(a.group(1)) if a else ""
                qb = _first_sentence(b.group(1)) if b else ""
                label = {"CHANGED": "This part was reworded.", "ADDED in B": "This part is new.",
                         "REMOVED from A": "This part was removed."}[kind]
                changes.append(Change(kind="neutral", category=Category.other, text=f"Demo: {label}",
                                      quote_a=qa, quote_b=qb))
            if not changes:  # documents mode: pair up the first finding of each side
                qa = re.findall(r'quote: "(.*)"', content.split("## Findings in B")[0])
                qb = re.findall(r'quote: "(.*)"', content.split("## Findings in B")[-1])
                if qa or qb:
                    changes.append(Change(kind="neutral", category=Category.other, text="Demo: the two documents differ.",
                                          quote_a=qa[0] if qa else "", quote_b=qb[0] if qb else ""))
            return CompareOutput(summary=f"Demo comparison: {len(changes)} differences found.", verdict="similar",
                                 changes=changes)

        raise NotImplementedError(schema)

    def text(self, *, system, content, max_tokens=16000):
        return "Demo mode cannot read screenshots. Use a provider with a vision model to enable OCR."


_NOT_NAMES = set("""These Terms Service Services This That When Your Users User Free Trials Changes Content
Information Sharing Termination Disclaimer Limitation Liability Dispute Resolution Subscriptions Billing
Privacy Policy Agreement Account Accounts Payment Data Section Welcome Please Note Effective Last Updated""".split())


def _guess_name(content: str) -> str:
    """Most frequent capitalised word that isn't a common heading word (e.g. 'Streamly')."""
    from collections import Counter

    words = Counter(w for w in re.findall(r"\b[A-Z][a-z]{3,}\b", content) if w not in _NOT_NAMES)
    return words.most_common(1)[0][0] if words else "Demo"


def _first_sentence(text: str) -> str:
    parts = re.split(r"(?<=[.!?])\s+", text.strip())
    # skip section numbers like "2." that the split leaves as their own "sentence"
    return next((p for p in parts if len(p) >= 20), parts[0] if parts else text)
