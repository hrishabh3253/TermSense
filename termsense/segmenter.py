"""Stage 1 (no LLM): clean captured text and split it into numbered clauses."""

from __future__ import annotations

import re
import unicodedata
from typing import List

from .models import Clause

MAX_CLAUSE_CHARS = 1500
MIN_CLAUSE_CHARS = 60

_HEADING_RE = re.compile(
    r"^\s*((section|article|clause)\s+\d+|\d+(\.\d+)*[.)]?\s+[A-Z]|[IVXLC]+\.\s+[A-Z]|[A-Z][A-Z \-&,]{3,60}$)",
    re.IGNORECASE,
)
_NOISE_RE = re.compile(
    r"^(home|menu|log ?in|sign ?(in|up)|search|skip to (main )?content|accept( all)?( cookies)?|"
    r"cookie settings|back to top|share|print|©.*|copyright.*|all rights reserved\.?|"
    r"\d+|page \d+( of \d+)?)$",
    re.IGNORECASE,
)
_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.;:!?])\s+(?=[A-Z(\"'])")


def normalize(text: str) -> str:
    text = unicodedata.normalize("NFKC", text)
    text = text.replace(" ", " ").replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def _is_noise(line: str) -> bool:
    s = line.strip()
    if not s:
        return False
    if _NOISE_RE.match(s):
        return True
    # Short menu-like fragments with no sentence punctuation (e.g. "Pricing", "About us").
    return len(s.split()) <= 3 and not re.search(r"[.:;]", s) and not _HEADING_RE.match(s)


def _split_long(text: str) -> List[str]:
    if len(text) <= MAX_CLAUSE_CHARS:
        return [text]
    parts, current = [], ""
    for sentence in _SENTENCE_SPLIT_RE.split(text):
        if current and len(current) + len(sentence) + 1 > MAX_CLAUSE_CHARS:
            parts.append(current)
            current = sentence
        else:
            current = f"{current} {sentence}".strip()
    if current:
        parts.append(current)
    # A single enormous "sentence" (no punctuation): hard-wrap it.
    out: List[str] = []
    for p in parts:
        while len(p) > MAX_CLAUSE_CHARS * 2:
            out.append(p[:MAX_CLAUSE_CHARS])
            p = p[MAX_CLAUSE_CHARS:]
        out.append(p)
    return out


def segment(text: str) -> List[Clause]:
    """Return clauses C1..Cn. Headings are attached to the paragraph that follows them."""
    text = normalize(text)
    lines = [ln for ln in text.split("\n") if not _is_noise(ln)]

    paragraphs: List[str] = []
    buf: List[str] = []
    for line in lines:
        s = line.strip()
        if not s:
            if buf:
                paragraphs.append(" ".join(buf))
                buf = []
            continue
        # A numbered heading starts a new paragraph even without a blank line.
        if buf and _HEADING_RE.match(s) and len(s) < 120:
            paragraphs.append(" ".join(buf))
            buf = []
        buf.append(s)
    if buf:
        paragraphs.append(" ".join(buf))

    # Merge tiny paragraphs (headings, one-liners) into the next one.
    merged: List[str] = []
    carry = ""
    for p in paragraphs:
        p = f"{carry} {p}".strip() if carry else p
        if len(p) < MIN_CLAUSE_CHARS:
            carry = p
            continue
        carry = ""
        merged.append(p)
    if carry:
        if merged:
            merged[-1] = f"{merged[-1]} {carry}"
        else:
            merged.append(carry)

    pieces: List[str] = []
    for p in merged:
        pieces.extend(_split_long(p))

    return [Clause(id=f"C{i}", text=t) for i, t in enumerate(pieces, start=1)]


def chunk_clauses(clauses: List[Clause], max_chars: int) -> List[List[Clause]]:
    chunks: List[List[Clause]] = []
    current: List[Clause] = []
    size = 0
    for c in clauses:
        if current and size + len(c.text) > max_chars:
            chunks.append(current)
            current, size = [], 0
        current.append(c)
        size += len(c.text)
    if current:
        chunks.append(current)
    return chunks


def format_clauses(clauses: List[Clause]) -> str:
    return "\n\n".join(f"[{c.id}] {c.text}" for c in clauses)
