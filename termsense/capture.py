"""Grab text from wherever the user is looking — only when they press the hotkey.

1. Windows UI Automation: reads real text from installer EULA boxes, dialogs, browsers, editors.
2. Fallback: screenshot of the active window, transcribed by the provider's vision model (visible part only).
3. Clipboard.
"""

from __future__ import annotations

import base64
import io
import time
from dataclasses import dataclass
from typing import Optional, Tuple

from .llm import LLM

MAX_CONTROLS = 4000
MAX_SECONDS = 6.0


@dataclass
class Capture:
    text: str
    title: str
    method: str  # uia | ocr | clipboard
    bbox: Optional[Tuple[int, int, int, int]] = None


def window_text(window_name: Optional[str] = None) -> Capture:
    """Read all text exposed by the foreground window (or a window by title) through UI Automation."""
    import uiautomation as auto

    with auto.UIAutomationInitializerInThread():
        if window_name:
            window = auto.WindowControl(searchDepth=1, SubName=window_name)
            if not window.Exists(3):
                return Capture("", "", "uia")
        else:
            window = auto.GetForegroundControl()
        if window is None:
            return Capture("", "", "uia")
        # Climb to the top-level window (the foreground control can be a child).
        top = window.GetTopLevelControl() or window
        title = top.Name or ""
        rect = top.BoundingRectangle
        bbox = (rect.left, rect.top, rect.right, rect.bottom)

        pieces: list[str] = []
        seen: set[str] = set()
        start = time.time()

        def add(s: Optional[str]) -> None:
            s = (s or "").strip()
            if len(s) > 1 and s not in seen:
                seen.add(s)
                pieces.append(s)

        count = 0
        for control, _depth in auto.WalkControl(top, includeTop=True, maxDepth=40):
            count += 1
            if count > MAX_CONTROLS or time.time() - start > MAX_SECONDS:
                break
            ctype = control.ControlTypeName
            try:
                if ctype in ("DocumentControl", "EditControl"):
                    tp = control.GetPattern(auto.PatternId.TextPattern)
                    if tp:
                        add(tp.DocumentRange.GetText(-1))
                        continue
                    vp = control.GetPattern(auto.PatternId.ValuePattern)
                    if vp:
                        add(vp.Value)
                        continue
                if ctype in ("TextControl", "DocumentControl", "EditControl", "ListItemControl"):
                    add(control.Name)
            except Exception:
                continue  # some controls throw when queried; skip them

        # A document's full text also appears as individual Text children: drop pieces
        # already contained in a bigger piece.
        pieces.sort(key=len, reverse=True)
        kept: list[str] = []
        for p in pieces:
            if not any(p in k for k in kept):
                kept.append(p)
        return Capture("\n\n".join(kept), title, "uia", bbox)


OCR_SYSTEM = """Transcribe all legal / terms / policy text visible in this screenshot exactly as written,
preserving headings and paragraph breaks. Ignore window chrome, buttons, menus and ads.
Output only the transcribed text. If there is no such text, output nothing."""


def screenshot_text(llm: LLM, bbox: Optional[Tuple[int, int, int, int]]) -> Capture:
    from PIL import ImageGrab

    img = ImageGrab.grab(bbox=bbox, all_screens=True)
    img.thumbnail((1568, 1568))  # the API downsizes larger images anyway
    buf = io.BytesIO()
    img.convert("RGB").save(buf, format="PNG")
    content = [
        {"type": "image", "source": {"type": "base64", "media_type": "image/png",
                                     "data": base64.standard_b64encode(buf.getvalue()).decode()}},
        {"type": "text", "text": "Transcribe the terms text in this window."},
    ]
    return Capture(llm.text(system=OCR_SYSTEM, content=content), "", "ocr", bbox)


def clipboard_text() -> Capture:
    import pyperclip

    return Capture(pyperclip.paste() or "", "Clipboard", "clipboard")
