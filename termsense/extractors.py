"""Turn files (PDF, DOCX, HTML, TXT) into plain text."""

from __future__ import annotations

import io
from html.parser import HTMLParser
from pathlib import Path


class _HTMLText(HTMLParser):
    _SKIP = {"script", "style", "noscript", "nav", "header", "footer", "svg", "button", "form"}
    _BLOCK = {"p", "div", "li", "br", "h1", "h2", "h3", "h4", "h5", "h6", "section", "article", "tr", "td"}

    def __init__(self) -> None:
        super().__init__()
        self.parts: list[str] = []
        self._skip_depth = 0

    def handle_starttag(self, tag, attrs):
        if tag in self._SKIP:
            self._skip_depth += 1
        elif tag in self._BLOCK:
            self.parts.append("\n\n" if tag.startswith("h") or tag in {"p", "section"} else "\n")

    def handle_endtag(self, tag):
        if tag in self._SKIP and self._skip_depth:
            self._skip_depth -= 1
        elif tag in self._BLOCK:
            self.parts.append("\n")

    def handle_data(self, data):
        if not self._skip_depth:
            self.parts.append(data)


def html_to_text(html: str) -> str:
    p = _HTMLText()
    p.feed(html)
    return "".join(p.parts)


def pdf_to_text(data: bytes) -> str:
    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(data))
    return "\n\n".join((page.extract_text() or "") for page in reader.pages)


def docx_to_text(data: bytes) -> str:
    import docx  # python-docx

    document = docx.Document(io.BytesIO(data))
    return "\n\n".join(p.text for p in document.paragraphs)


def _decode(data: bytes) -> str:
    for enc in ("utf-8-sig", "utf-16", "cp1252"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")


def extract(filename: str, data: bytes) -> str:
    ext = Path(filename).suffix.lower()
    if ext == ".pdf":
        return pdf_to_text(data)
    if ext == ".docx":
        return docx_to_text(data)
    if ext in {".html", ".htm"}:
        return html_to_text(_decode(data))
    if ext in {".txt", ".md", ".rtf", ""}:
        return _decode(data)
    raise ValueError(f"Unsupported file type: {ext} (use PDF, DOCX, HTML or TXT)")


def extract_path(path: str | Path) -> str:
    p = Path(path)
    return extract(p.name, p.read_bytes())
