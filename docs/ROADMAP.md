# TermSense — Roadmap

Goal: a Windows app that, on demand, grabs the Terms & Conditions / Privacy Policy / EULA you
are looking at (web page, installer window, PDF, clipboard) and has a team of AI agents turn it
into short, plain-language bullet points with red / yellow / green risk flags — every bullet
backed by an exact quote from the original text.

## Phase 0 — Foundations
- [x] Project layout, virtual env, dependency list
- [x] Roadmap + tech stack docs
- [x] Config via environment variables (API key, model names, port)

## Phase 1 — Core agent pipeline (the brain)
- [x] **Segmenter** (plain code): clean noise, split into numbered clauses `C1, C2 …`
- [x] **Classifier agent**: tags each clause with topics (data sharing, auto-renewal, arbitration …),
      runs on chunks in parallel
- [x] **Risk analyst agent**: per-topic findings with severity + exact quotes
- [x] **Simplifier agent**: plain-language bullets (≈ 8th-grade reading level), TL;DR, overall verdict
- [x] **Verifier agent**: drops any bullet whose quote is not really in the document, then has the
      model double-check the bullet says what the quote says
- [x] **Orchestrator**: runs the agents in order, reports progress, handles refusals / errors
- [x] CLI: `python -m termsense.cli file.txt`

## Phase 2 — Local server + results UI
- [x] FastAPI server on `127.0.0.1:8765` (local only)
- [x] Job API with progress stages (`POST /api/jobs`, `GET /api/jobs/{id}`)
- [x] File upload: PDF, DOCX, HTML, TXT
- [x] Web UI: paste / upload, live progress, colour-coded bullets, "show original clause"
- [x] History of past analyses saved to disk
- [x] Protection against random websites calling the local API (custom header + CORS)

## Phase 3 — Browser extension (Chrome / Edge)
- [x] "Analyze this page" popup button
- [x] Right-click → "Analyze selected text with TermSense"

## Phase 4 — Desktop capture (works anywhere in Windows)
- [x] Tray icon that starts the server
- [x] Global hotkey `Ctrl+Alt+T`: read the active window's text via Windows UI Automation
      (installer EULAs, app dialogs, text boxes)
- [x] Fallback: screenshot of the active window → a vision model transcribes it (no Tesseract needed)
- [x] Clipboard analysis `Ctrl+Alt+C`, "Analyze file…" picker

## Phase 5 — Quality
- [x] Unit tests (segmenter, verifier, pipeline with a fake LLM, server)
- [ ] Eval set: 15–20 real T&Cs with hand-written key points; measure recall of red flags and
      hallucination rate (needs an API key + your labelling)
- [x] Caching results by document hash so re-opening the same ToS is instant and free

## Phase 6 — Packaging / stretch ideas
- [ ] PyInstaller single `.exe` + start-with-Windows option
- [ ] "What changed?" diff when a site updates its terms
- [ ] Compare two services side by side
- [ ] Offline mode with a small local model (limited by 4 GB VRAM)

## Added: open-model providers
- [x] OpenAI-compatible backend: Groq, Cerebras, OpenRouter, Gemini, Ollama (local), any custom endpoint
- [x] Auto-pick provider from whichever key is in `.env`; per-provider defaults for models, parallelism, chunk size
- [x] JSON-in-prompt + validation + repair retry for models without strict structured output
- [x] Rate-limit retries honouring `retry-after` (free tiers)
- [x] Groq defaults verified against live model list (Llama models retired → gpt-oss-120b / 20b)
- [x] Real run on sample: all key traps + escape hatches found, 0 bullets dropped (2 runs, 38–90 s)
- [ ] Verify Cerebras / Gemini / OpenRouter defaults when keys are available

## Added: features, accounts, hosting
- [x] Database storage (SQLite locally, Postgres hosted); old JSON history imported automatically
- [x] Risk score 0–100 + topic breakdown chart + dashboard
- [x] Ask-a-question agent (BM25 retrieval + grounded quotes)
- [x] Compare / track changes (clause alignment, word diff, Compare agent, auto "new version" detection)
- [x] Share links (read-only), Markdown export, delete
- [x] Accounts: email + password (scrypt), Google OAuth, sessions, API tokens, login throttling, delete account
- [x] Per-user daily limit for AI actions; security headers + CSP
- [x] Extension settings: any server + API token
- [x] Dockerfile + render.yaml
- [ ] Deploy to Render and test Google sign-in with real credentials
- [ ] Password reset by email (needs an email provider)
