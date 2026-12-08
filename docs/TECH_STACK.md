# TermSense — Tech Stack

| Layer | Choice | Why |
|---|---|---|
| Language | Python 3.11 | One language for agents, server and Windows automation |
| LLM | Pluggable: open models via any OpenAI-compatible API (Groq, Cerebras, OpenRouter, Gemini, Ollama, custom) using `httpx`; or Claude via the `anthropic` SDK | Free tiers / local models; same agents run on any backend |
| Structured output | Pydantic schemas → JSON Schema in the prompt + `json_object` mode, validated, one repair retry (open models); native structured outputs (Claude) | Open models don't all support strict schemas |
| Main model | `claude-opus-5-5` | Risk analysis, simplifying, verifying — the judgement-heavy steps |
| Bulk model | `claude-haiku-5-5` | Clause classification: many small calls, very cheap. Change with `TERMSENSE_FAST_MODEL` |
| Agent data contracts | Pydantic models + `client.messages.parse(output_format=...)` | Each agent returns validated, typed JSON to the next one |
| Orchestration | Plain Python pipeline + `ThreadPoolExecutor` | Fixed, predictable flow; parallel chunk classification |
| Local API | FastAPI + Uvicorn on `127.0.0.1:8765` | Shared entry point for extension, tray app, web UI |
| UI | Static HTML + vanilla JS app (router, views, charts) served by FastAPI, strict CSP | No build step |
| Storage | SQLAlchemy 2 — SQLite (desktop) / Postgres via psycopg 3 (hosted) | Same code both ways; history, cache, Q&A, comparisons |
| Accounts | Email + password (stdlib scrypt), Google OAuth 2 (httpx), server-side sessions, hashed API tokens | No extra auth service; off in desktop mode |
| Extra agents | Q&A (BM25 retrieval + grounded quotes), Compare (difflib clause alignment + word diff) | Small prompts fit free-tier limits |
| Hosting | Docker + Render Blueprint (`render.yaml`) | Free tier, https, Postgres |
| Browser capture | Chrome/Edge Manifest V3 extension | Reads page text / selection, posts to local API |
| Desktop capture | `uiautomation` (Windows UI Automation) | Reads text from installer and app windows |
| OCR fallback | Screenshot (`Pillow.ImageGrab`) → provider's vision model (if the provider has one) | No Tesseract install needed |
| Hotkeys / tray | `keyboard`, `pystray` | Global shortcut + system-tray icon |
| File parsing | `pypdf`, `python-docx`, stdlib `html.parser` | PDF / DOCX / HTML input |
| Tests | `pytest` with a fake LLM | Tests run offline and free |

## Agent pipeline

```
text ─► Segmenter ─► Classifier (parallel chunks, fast model e.g. gpt-oss-20b)
                         │  relevant clauses grouped by topic
                         ▼
                    Risk analyst (main model e.g. gpt-oss-120b) ─► findings + quotes
                         ▼
                    Simplifier (main model) ─► plain bullets, TL;DR, verdict
                         ▼
                    Verifier (code quote-check + main-model fact-check) ─► final report
```

## Privacy rules built in
- Capture happens **only** when you press the hotkey / click the button — never in the background.
- The server binds to `127.0.0.1` only and rejects requests from ordinary web pages.
- Captured text goes only to the LLM provider you configure (or nowhere, with Ollama); history is stored locally in `data/history/`.
