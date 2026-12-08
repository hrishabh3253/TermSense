"""LLM backends. Agents ask for typed (Pydantic) answers through the `LLM` protocol.

Agents depend on the `LLM` protocol, not on the SDK directly, which lets tests swap in a fake.
"""

from __future__ import annotations

from typing import Any, List, Protocol, Type, TypeVar, Union

from pydantic import BaseModel

from .config import PROVIDERS, settings

T = TypeVar("T", bound=BaseModel)
Content = Union[str, List[dict]]


class LLMError(RuntimeError):
    pass


class LLMRefusal(LLMError):
    pass


class LLM(Protocol):
    def structured(
        self,
        *,
        system: str,
        content: Content,
        schema: Type[T],
        fast: bool = False,
        effort: str = "medium",
        max_tokens: int = 16000,
    ) -> T: ...

    def text(self, *, system: str, content: Content, max_tokens: int = 16000) -> str: ...


class ClaudeLLM:
    """Real implementation backed by the official `anthropic` SDK."""

    def __init__(self, client: Any = None, model: str = "", fast_model: str = ""):
        import anthropic

        self._anthropic = anthropic
        self.client = client or anthropic.Anthropic(max_retries=4)
        claude = PROVIDERS["anthropic"]
        use_settings = settings.provider.name == "anthropic"
        self.model = model or (settings.model if use_settings else claude.model)
        self.fast_model = fast_model or (settings.fast_model if use_settings else claude.fast_model)

    # Models that support server-side refusal fallbacks ("default" routing picks the fallback model).
    _FALLBACK_MODELS = ("claude-opus-5-5", "claude-sonnet-5-5", "claude-fable-5-2", "claude-fable-5-1", "claude-opus-5")

    def _call(self, model: str, **kwargs: Any) -> Any:
        a = self._anthropic
        try:
            if model in self._FALLBACK_MODELS:
                kwargs.update(betas=["server-side-fallback-2026-07-01"], fallbacks="default")
                api = self.client.beta.messages
            else:
                api = self.client.messages
            if "output_format" in kwargs:
                return api.parse(model=model, **kwargs)
            return api.create(model=model, **kwargs)
        except a.AuthenticationError as e:
            raise LLMError("Claude API key missing or invalid. Set ANTHROPIC_API_KEY in termsense/.env") from e
        except a.RateLimitError as e:
            raise LLMError("Claude API rate limit hit — try again in a minute.") from e
        except a.APIConnectionError as e:
            raise LLMError("Could not reach the Claude API — check your internet connection.") from e
        except a.APIStatusError as e:
            raise LLMError(f"Claude API error {e.status_code}: {e.message}") from e

    @staticmethod
    def _check_stop(response: Any) -> None:
        if response.stop_reason == "refusal":
            raise LLMRefusal("The model declined to analyse this text.")
        if response.stop_reason == "max_tokens":
            raise LLMError("Model output was cut off (max_tokens). The document may be too large.")

    def structured(self, *, system, content, schema, fast=False, effort="medium", max_tokens=16000):
        response = self._call(
            self.fast_model if fast else self.model,
            max_tokens=max_tokens,
            system=system,
            messages=[{"role": "user", "content": content}],
            output_format=schema,
            output_config={"effort": effort},
        )
        self._check_stop(response)
        parsed = response.parsed_output
        if parsed is None:
            raise LLMError(f"Model returned no parsable {schema.__name__}.")
        return parsed

    def text(self, *, system, content, max_tokens=16000):
        response = self._call(
            self.model,
            max_tokens=max_tokens,
            system=system,
            messages=[{"role": "user", "content": content}],
            output_config={"effort": "low"},
        )
        self._check_stop(response)
        return "".join(b.text for b in response.content if b.type == "text")


def make_llm() -> LLM:
    """Build the backend chosen by TERMSENSE_PROVIDER (or the first provider whose API key is set)."""
    import os

    if os.getenv("TERMSENSE_DEMO") == "1":
        from .fake_llm import FakeLLM

        return FakeLLM()
    p = settings.provider
    if p.name == "anthropic":
        return ClaudeLLM()
    from .openai_compat import OpenAICompatLLM

    return OpenAICompatLLM(
        base_url=p.base_url, api_key=os.getenv(p.key_env, "") if p.key_env else "",
        model=settings.model, fast_model=settings.fast_model, vision_model=settings.vision_model,
        json_mode=p.json_mode, max_tokens=p.max_tokens, provider_label=p.label, key_env=p.key_env, signup=p.signup,
    )
