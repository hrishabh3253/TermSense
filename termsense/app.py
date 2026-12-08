"""Desktop app: tray icon + global hotkeys + the local server, all in one process.

Run:  python -m termsense           (add --demo to run without an API key)
Hotkeys:
  Ctrl+Alt+T  explain the terms in the active window (installer, app, browser...)
  Ctrl+Alt+C  explain the text on the clipboard
"""

from __future__ import annotations

import os
import sys
import threading
import webbrowser

from .config import settings
from .jobs import JobManager, is_demo

HOTKEY_WINDOW = "ctrl+alt+t"
HOTKEY_CLIPBOARD = "ctrl+alt+c"
MIN_CHARS = 300
BASE_URL = f"http://{settings.host}:{settings.port}"


class TermSenseApp:
    def __init__(self) -> None:
        self.manager = JobManager()
        self.icon = None
        self._busy = threading.Lock()

    # ------------------------------------------------------------------ server

    def start_server(self) -> None:
        import uvicorn

        from .server import create_app

        config = uvicorn.Config(create_app(self.manager), host=settings.host, port=settings.port, log_level="warning")
        threading.Thread(target=uvicorn.Server(config).run, daemon=True, name="server").start()

    # ------------------------------------------------------------------ actions

    def notify(self, msg: str) -> None:
        print(msg)
        if self.icon is not None:
            try:
                self.icon.notify(msg, "TermSense")
            except Exception:
                pass

    def _submit(self, text: str, title: str, source: str) -> None:
        job = self.manager.submit(text, title, source)
        webbrowser.open(f"{BASE_URL}/r/{job.id}")

    def _guarded(self, fn) -> None:
        """Run an action in the background; ignore presses while one is already running."""
        def run():
            if not self._busy.acquire(blocking=False):
                return
            try:
                fn()
            except Exception as e:
                self.notify(f"Something went wrong: {e}")
            finally:
                self._busy.release()
        threading.Thread(target=run, daemon=True).start()

    def explain_window(self) -> None:
        def run():
            from .capture import screenshot_text, window_text

            self.notify("Reading the active window...")
            cap = window_text()
            if len(cap.text) < MIN_CHARS:
                if is_demo():
                    self.notify("Couldn't read text from this window (screenshot reading needs an API key).")
                    return
                self.notify("No readable text found, reading a screenshot instead...")
                ocr = screenshot_text(self.manager.pipeline.llm, cap.bbox)
                ocr.title = cap.title
                cap = ocr
            if len(cap.text) < MIN_CHARS:
                self.notify("Didn't find enough terms text in this window.")
                return
            self._submit(cap.text, cap.title or "Active window", f"window ({cap.method})")
        self._guarded(run)

    def explain_clipboard(self) -> None:
        def run():
            from .capture import clipboard_text

            cap = clipboard_text()
            if len(cap.text.strip()) < MIN_CHARS:
                self.notify("Copy some terms text first (Ctrl+A, Ctrl+C), then press Ctrl+Alt+C.")
                return
            self._submit(cap.text, cap.text.strip()[:60], "clipboard")
        self._guarded(run)

    def explain_file(self) -> None:
        def run():
            import tkinter as tk
            from tkinter import filedialog

            from .extractors import extract_path

            root = tk.Tk()
            root.withdraw()
            root.attributes("-topmost", True)
            path = filedialog.askopenfilename(title="Choose a terms document",
                                              filetypes=[("Documents", "*.pdf *.docx *.html *.htm *.txt *.md")])
            root.destroy()
            if path:
                self._submit(extract_path(path), os.path.basename(path), "file")
        self._guarded(run)

    # ------------------------------------------------------------------ main loop

    def run(self) -> None:
        import keyboard
        import pystray

        from .icon import make_icon

        self.start_server()
        keyboard.add_hotkey(HOTKEY_WINDOW, self.explain_window)
        keyboard.add_hotkey(HOTKEY_CLIPBOARD, self.explain_clipboard)

        menu = pystray.Menu(
            pystray.MenuItem("Open TermSense", lambda: webbrowser.open(BASE_URL), default=True),
            pystray.MenuItem("Explain clipboard text  (Ctrl+Alt+C)", lambda: self.explain_clipboard()),
            pystray.MenuItem("Explain a file...", lambda: self.explain_file()),
            pystray.MenuItem("Active window: press Ctrl+Alt+T", None, enabled=False),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Quit", lambda icon: icon.stop()),
        )
        title = "TermSense (demo mode)" if is_demo() else "TermSense"
        self.icon = pystray.Icon("termsense", make_icon(64), title, menu)
        print(f"{title} running. Web UI: {BASE_URL}  Hotkeys: Ctrl+Alt+T (window), Ctrl+Alt+C (clipboard)")
        self.icon.run(setup=lambda icon: (setattr(icon, "visible", True),
                                         self.notify("Running. Press Ctrl+Alt+T on any terms window.")))
        keyboard.unhook_all()


def main() -> None:
    if "--demo" in sys.argv:
        os.environ["TERMSENSE_DEMO"] = "1"
    TermSenseApp().run()


if __name__ == "__main__":
    main()
