# TermSense

Press a hotkey on any Terms & Conditions, Privacy Policy or EULA (in a browser, an installer or
an app) and a team of AI agents explains it in plain bullet points, flagged red / yellow / green.
Every bullet links back to the exact sentence it came from.

## Features

- **Plain-language points** flagged red / yellow / green, each linked to the exact sentence (verified)
- **Risk score 0–100** and a per-topic breakdown chart
- **Ask questions** about the terms ("Can I get a refund?"); answers quote the document only
- **Compare & track changes**: two versions of the same terms (word-level diff + what got worse/better),
  or two different services; TermSense offers this automatically when a service's terms changed
- **Instant repeats**: identical documents come from cache (no AI call, no quota)
- **Share** a read-only link, **export** Markdown, **print** / save as PDF
- **Dashboard** of everything you've analysed
- **Accounts** (hosted mode): email + password and Google sign-in, private history, API tokens for the extension
- Capture from **anywhere**: hotkeys + tray (desktop), browser extension, paste or upload

- **Roadmap:** [docs/ROADMAP.md](docs/ROADMAP.md)
- **Tech stack & architecture:** [docs/TECH_STACK.md](docs/TECH_STACK.md)

## The agents

| # | Agent | Model (Groq default) | Job |
|---|---|---|---|
| 1 | Segmenter | (code) | Clean noise, split into clauses `C1…Cn` |
| 2 | Classifier | fast model (gpt-oss-20b) | Tag each clause by topic, skip boilerplate — batches run in parallel |
| 3 | Risk analyst | main model (gpt-oss-120b) | Findings with severity + verbatim quote |
| 4 | Simplifier | main model | Plain-language bullets, TL;DR, overall verdict |
| 5 | Verifier | code + main model | Drop bullets whose quote isn't in the text; fact-check the rest |

## LLM providers (free / open models)

Put **one** key in `.env`; TermSense picks the first it finds, or set `TERMSENSE_PROVIDER`.

| Provider | `.env` line | Default models | Free key |
|---|---|---|---|
| Groq | `GROQ_API_KEY=` | openai/gpt-oss-120b / openai/gpt-oss-20b (no vision model) | <https://console.groq.com/keys> |
| Cerebras | `CEREBRAS_API_KEY=` | llama-3.3-70b / llama3.1-8b | <https://cloud.cerebras.ai> |
| Google Gemini | `GEMINI_API_KEY=` | gemini-2.5-flash / -flash-lite | <https://aistudio.google.com/apikey> |
| OpenRouter | `OPENROUTER_API_KEY=` | meta-llama/llama-3.3-70b-instruct:free | <https://openrouter.ai/keys> |
| Ollama (local, offline) | `TERMSENSE_PROVIDER=ollama` | llama3.2 | no key — install Ollama |
| Any OpenAI-compatible | `TERMSENSE_PROVIDER=custom` + `TERMSENSE_BASE_URL` + `TERMSENSE_API_KEY` | set `TERMSENSE_MODEL` | — |
| Anthropic Claude | `ANTHROPIC_API_KEY=` | claude-opus-5-5 / claude-haiku-5-5 | paid |

Override models with `TERMSENSE_MODEL`, `TERMSENSE_FAST_MODEL`, `TERMSENSE_VISION_MODEL`.
Free tiers have low rate limits: TermSense retries automatically; lower `TERMSENSE_WORKERS` if you still hit them.

## Setup (Windows)

```powershell
cd "E:\New folder\termsense"
python -m venv .venv
.\.venv\Scripts\pip install -r requirements.txt
copy .env.example .env   # then put e.g. your GROQ_API_KEY in .env
```

## Run

```powershell
.\.venv\Scripts\python -m termsense          # tray app + hotkeys + web UI
.\.venv\Scripts\python -m termsense --demo   # same, offline keyword rules, no API key needed
```

- **Ctrl+Alt+T** – explain the terms in the active window (UI Automation, screenshot fallback)
- **Ctrl+Alt+C** – explain the text on the clipboard
- Tray menu → *Explain a file…* (PDF, DOCX, HTML, TXT)
- Web UI: <http://127.0.0.1:8765> (paste text, upload, history)

Other entry points:

```powershell
.\.venv\Scripts\python -m termsense.cli samples\sample_tos.txt     # command line
.\.venv\Scripts\python -m termsense.server                          # server only
```

## Browser extension (Chrome / Edge)

1. Open `chrome://extensions` (or `edge://extensions`), turn on **Developer mode**.
2. **Load unpacked** → select the `extension` folder.
3. With the TermSense app running, click the icon on any terms page, or select text →
   right-click → *Explain selected terms with TermSense*.

## Deploy to Render (hosted website with accounts)

Online, the website + browser extension work; hotkeys and the tray icon stay desktop-only.

1. Put this folder in a GitHub repository (the `.gitignore` keeps `.env`, `.venv` and `data/` out).
2. Render → **New → Blueprint** → choose the repo. [render.yaml](render.yaml) creates the web
   service (Docker) and a Postgres database.
3. When asked, fill in `GROQ_API_KEY`. After the first deploy, set `TERMSENSE_PUBLIC_URL` to the
   service URL (e.g. `https://termsense.onrender.com`) and redeploy.
4. Optional Google sign-in: Google Cloud Console → APIs & Services → Credentials → OAuth client
   (Web). Authorised redirect URI: `https://<your-site>/auth/google/callback`. Put the client ID and
   secret in `GOOGLE_CLIENT_ID` / `GOOGLE_CLIENT_SECRET`.
5. Browser extension: Account → *Create token*, then extension → Settings → your site address + token.

Notes: Render's free web service sleeps when idle (first request ~1 min); check Render's current
terms for the free Postgres (it has had an expiry). Any Postgres works via `DATABASE_URL`.
Each user gets `TERMSENSE_DAILY_LIMIT` AI actions per day (default 25) to protect your API quota.

Run the hosted mode locally: `.\.venv\Scripts\python -m termsense.server --auth`

## Tests

```powershell
.\.venv\Scripts\python -m pytest -q
```

Tests use `FakeLLM` (keyword rules) and a mocked HTTP transport, so they run offline and cost nothing.

## Privacy

Capture only happens when you press a hotkey or click a button. The server listens on
127.0.0.1 only and refuses requests from ordinary websites. Text is sent only to the LLM provider you configure (nowhere, with Ollama);
history is kept locally in `data/history/`.
