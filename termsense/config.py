"""Settings, read from environment variables (or a local .env file)."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def _load_dotenv() -> None:
    """Minimal .env loader so users can keep their key in termsense/.env."""
    env_file = PROJECT_ROOT / ".env"
    if not env_file.exists():
        return
    for line in env_file.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


_load_dotenv()


@dataclass(frozen=True)
class Provider:
    """An LLM backend. Everything except Anthropic speaks the OpenAI-compatible chat API."""

    name: str
    label: str
    base_url: str = ""
    key_env: str = ""          # env var holding the API key ("" = no key needed)
    model: str = ""            # main model (risk analyst, simplifier, verifier)
    fast_model: str = ""       # cheap model (classifier)
    vision_model: str = ""     # for screenshot OCR ("" = not available)
    json_mode: bool = True     # supports response_format={"type": "json_object"}
    max_tokens: int = 8000     # output cap per call
    chunk_chars: int = 12_000  # clause text per classifier call
    max_workers: int = 4       # parallel classifier calls (free tiers have low rate limits)
    signup: str = ""


# Model names are defaults only: override with TERMSENSE_MODEL / TERMSENSE_FAST_MODEL /
# TERMSENSE_VISION_MODEL when a provider renames or retires one.
PROVIDERS = {
    "groq": Provider(
        "groq", "Groq", "https://api.groq.com/openai/v1", "GROQ_API_KEY",
        model="openai/gpt-oss-120b", fast_model="openai/gpt-oss-20b", max_workers=2,
        signup="https://console.groq.com/keys"),
    "cerebras": Provider(
        "cerebras", "Cerebras", "https://api.cerebras.ai/v1", "CEREBRAS_API_KEY",
        model="llama-3.3-70b", fast_model="llama3.1-8b", max_workers=2,
        signup="https://cloud.cerebras.ai"),
    "openrouter": Provider(
        "openrouter", "OpenRouter", "https://openrouter.ai/api/v1", "OPENROUTER_API_KEY",
        model="meta-llama/llama-3.3-70b-instruct:free", fast_model="meta-llama/llama-3.3-70b-instruct:free",
        json_mode=False, max_workers=1, signup="https://openrouter.ai/keys"),
    "gemini": Provider(
        "gemini", "Google Gemini", "https://generativelanguage.googleapis.com/v1beta/openai", "GEMINI_API_KEY",
        model="gemini-2.5-flash", fast_model="gemini-2.5-flash-lite", vision_model="gemini-2.5-flash",
        max_tokens=16000, max_workers=2, signup="https://aistudio.google.com/apikey"),
    "ollama": Provider(
        "ollama", "Ollama (local)", "http://localhost:11434/v1", "",
        model="llama3.2", fast_model="llama3.2", max_tokens=4096, chunk_chars=4000, max_workers=1,
        signup="https://ollama.com/download"),
    "custom": Provider(
        "custom", "Custom OpenAI-compatible", "", "TERMSENSE_API_KEY", max_workers=2),
    "anthropic": Provider(
        "anthropic", "Anthropic Claude", "", "ANTHROPIC_API_KEY",
        model="claude-opus-5-5", fast_model="claude-haiku-5-5", vision_model="claude-opus-5-5",
        max_tokens=16000, signup="https://console.anthropic.com"),
}

# Auto-detect order when TERMSENSE_PROVIDER is not set: first one whose key is present.
_AUTO_ORDER = ("groq", "cerebras", "gemini", "openrouter", "anthropic")


def _resolve_provider() -> Provider:
    name = os.getenv("TERMSENSE_PROVIDER", "").strip().lower()
    if name:
        if name not in PROVIDERS:
            raise SystemExit(f"Unknown TERMSENSE_PROVIDER={name!r}. Choose one of: {', '.join(PROVIDERS)}")
        p = PROVIDERS[name]
    else:
        p = next((PROVIDERS[n] for n in _AUTO_ORDER if has_key(PROVIDERS[n].key_env)), PROVIDERS["groq"])
    if p.name == "custom":
        p = Provider(**{**p.__dict__, "base_url": os.getenv("TERMSENSE_BASE_URL", "")})
    return p


def has_key(env_name: str) -> bool:
    """True if a real-looking key is set (ignores empty values and '...' placeholders)."""
    v = os.getenv(env_name, "").strip() if env_name else ""
    return bool(v) and not v.endswith("...")


def _int_env(name: str, default: int) -> int:
    v = os.getenv(name)
    return int(v) if v else default



PROVIDER = _resolve_provider()


@dataclass(frozen=True)
class Settings:
    provider: Provider = PROVIDER
    model: str = field(default_factory=lambda: os.getenv("TERMSENSE_MODEL") or PROVIDER.model)
    fast_model: str = field(default_factory=lambda: os.getenv("TERMSENSE_FAST_MODEL") or PROVIDER.fast_model)
    vision_model: str = field(default_factory=lambda: os.getenv("TERMSENSE_VISION_MODEL") or PROVIDER.vision_model)
    # Local desktop: 127.0.0.1. Hosting (Render): TERMSENSE_HOST=0.0.0.0, and the host's PORT.
    host: str = field(default_factory=lambda: os.getenv("TERMSENSE_HOST", "127.0.0.1"))
    port: int = field(default_factory=lambda: int(os.getenv("PORT") or os.getenv("TERMSENSE_PORT", "8765")))
    # Characters of clause text sent to one classifier call.
    chunk_chars: int = field(default_factory=lambda: _int_env("TERMSENSE_CHUNK_CHARS", PROVIDER.chunk_chars))
    max_workers: int = field(default_factory=lambda: _int_env("TERMSENSE_WORKERS", PROVIDER.max_workers))
    # Hard cap on input size (~150k words) so a runaway capture can't burn credits.
    max_input_chars: int = 900_000
    data_dir: Path = field(default_factory=lambda: Path(os.getenv("TERMSENSE_DATA", PROJECT_ROOT / "data")))
    # SQLite file locally; any SQLAlchemy URL (e.g. Postgres on Render) when hosted.
    database_url: str = field(default_factory=lambda: os.getenv("DATABASE_URL", ""))
    # Accounts. Off for the local desktop app (single user); on for a hosted site.
    auth_enabled: bool = field(default_factory=lambda: os.getenv("TERMSENSE_AUTH", "0") == "1")
    # Public base URL of a hosted site, e.g. https://termsense.onrender.com (Google redirect, secure cookies).
    public_url: str = field(default_factory=lambda: os.getenv("TERMSENSE_PUBLIC_URL", "").rstrip("/"))
    google_client_id: str = field(default_factory=lambda: os.getenv("GOOGLE_CLIENT_ID", ""))
    google_client_secret: str = field(default_factory=lambda: os.getenv("GOOGLE_CLIENT_SECRET", ""))
    # Max LLM actions (new analyses, questions, comparisons) per user per 24 h. 0 = unlimited.
    daily_limit: int = field(default_factory=lambda: _int_env("TERMSENSE_DAILY_LIMIT", 0))

    def db_url(self) -> str:
        url = self.database_url
        if not url:
            return f"sqlite:///{(self.data_dir / 'termsense.db').as_posix()}"
        # Render / Heroku style URLs -> SQLAlchemy + psycopg 3 driver.
        for prefix in ("postgres://", "postgresql://"):
            if url.startswith(prefix):
                return "postgresql+psycopg://" + url[len(prefix):]
        return url

    def base_url(self) -> str:
        return self.public_url or f"http://127.0.0.1:{self.port}"


settings = Settings()
