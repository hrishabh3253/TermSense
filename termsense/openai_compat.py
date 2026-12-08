"""LLM backend for any OpenAI-compatible chat API: Groq, Cerebras, OpenRouter, Gemini, Ollama, ...

Open models don't all support strict JSON-schema output, so this asks for JSON in the prompt
(plus `response_format=json_object` where the provider supports it), validates the reply with
Pydantic, and gives the model one chance to repair invalid output.
"""

from __future__ import annotations

import json
import re
import time
from typing import Any, List, Optional, Type

import httpx
from pydantic import BaseModel, ValidationError

from .llm import Content, LLMError, LLMRefusal, T

_RETRY_STATUS = {408, 409, 425, 429, 500, 502, 503, 504}


class JSONModeError(LLMError):
    def __init__(self, failed_generation: str):
        super().__init__("Provider rejected malformed JSON")
        self.failed_generation = failed_generation


def to_openai_content(content: Content) -> Any:
    """Convert Anthropic-style content blocks (text / base64 image) to OpenAI chat format."""
    if isinstance(content, str):
        return content
    out: List[dict] = []
    for block in content:
        if block.get("type") == "text":
            out.append({"type": "text", "text": block["text"]})
        elif block.get("type") == "image":
            src = block["source"]
            out.append({"type": "image_url",
                        "image_url": {"url": f"data:{src['media_type']};base64,{src['data']}"}})
    return out


def extract_json(text: str) -> str:
    """Pull the JSON object out of a reply that may be wrapped in ``` fences or chatter."""
    text = text.strip()
    fence = re.search(r"```(?:json)?\s*(.*?)```", text, re.S)
    if fence:
        text = fence.group(1).strip()
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end < start:
        raise ValueError("no JSON object found in the reply")
    return text[start:end + 1]


def schema_instructions(schema: Type[BaseModel]) -> str:
    return (
        "\n\nOUTPUT FORMAT: reply with ONLY one JSON object (no prose, no markdown fences) that is "
        "valid against this JSON Schema. Use the exact enum values listed in the schema.\n"
        + json.dumps(schema.model_json_schema(), separators=(",", ":"))
    )


class OpenAICompatLLM:
    def __init__(
        self,
        *,
        base_url: str,
        api_key: str = "",
        model: str,
        fast_model: str = "",
        vision_model: str = "",
        json_mode: bool = True,
        max_tokens: int = 8000,
        provider_label: str = "LLM provider",
        key_env: str = "",
        signup: str = "",
        http_client: Optional[httpx.Client] = None,
        max_retries: int = 5,
        repair_attempts: int = 1,
    ):
        if not base_url:
            raise LLMError("No base URL for the LLM provider. Set TERMSENSE_BASE_URL in termsense/.env")
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.model = model
        self.fast_model = fast_model or model
        self.vision_model = vision_model
        self.json_mode = json_mode
        self.max_tokens = max_tokens
        self.label = provider_label
        self.key_env = key_env
        self.signup = signup
        self.max_retries = max_retries
        self.repair_attempts = repair_attempts
        self.http = http_client or httpx.Client(timeout=httpx.Timeout(180.0, connect=10.0))

    # ---- HTTP ----------------------------------------------------------------------------

    def _post(self, payload: dict) -> dict:
        if self.key_env and not self.api_key:
            where = f" (free key: {self.signup})" if self.signup else ""
            raise LLMError(f"No API key for {self.label}. Put {self.key_env}=... in termsense/.env{where}")
        if not payload["model"]:
            raise LLMError("No model name set. Put TERMSENSE_MODEL=... in termsense/.env")
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        url = f"{self.base_url}/chat/completions"
        for attempt in range(self.max_retries + 1):
            try:
                r = self.http.post(url, json=payload, headers=headers)
            except httpx.TransportError as e:
                if attempt < self.max_retries:
                    time.sleep(min(2 ** attempt, 20))
                    continue
                raise LLMError(f"Could not reach {self.label} at {self.base_url} — is it running / are you online?") from e
            if r.status_code in _RETRY_STATUS and attempt < self.max_retries:
                time.sleep(self._retry_delay(r, attempt))
                continue
            if r.status_code in (401, 403):
                hint = f" Set {self.key_env} in termsense/.env" if self.key_env else ""
                raise LLMError(f"{self.label} rejected the API key ({r.status_code}).{hint}")
            if r.status_code == 413:
                raise LLMError(f"{self.label}: document too large for this model / free-tier limit. "
                               "Try a smaller selection or another provider.")
            if r.status_code == 429:
                raise LLMError(f"{self.label} rate limit hit (free tier). Wait a minute and try again.")
            if r.status_code == 400 and payload.get("response_format"):
                failed = self._json_mode_failure(r)
                if failed is not None:  # provider's strict JSON check rejected the reply
                    raise JSONModeError(failed)
            if r.status_code >= 400:
                raise LLMError(f"{self.label} error {r.status_code}: {self._error_message(r)}")
            return r.json()
        raise LLMError(f"{self.label} kept failing after {self.max_retries} retries.")  # pragma: no cover

    @staticmethod
    def _retry_delay(r: httpx.Response, attempt: int) -> float:
        ra = r.headers.get("retry-after")
        try:
            if ra is not None:
                return min(float(ra), 60.0)
        except ValueError:
            pass
        return min(2.0 * 2 ** attempt, 30.0)

    @staticmethod
    def _json_mode_failure(r: httpx.Response) -> Optional[str]:
        """Groq & co. return 400 json_validate_failed when the model's JSON is malformed; the
        rejected text is often in error.failed_generation. Returns that text ("" if absent) or None."""
        try:
            err = r.json().get("error") or {}
        except ValueError:
            return None
        if not isinstance(err, dict):
            return None
        if err.get("code") == "json_validate_failed" or "validate json" in str(err.get("message", "")).lower():
            return str(err.get("failed_generation") or "")
        return None

    @staticmethod
    def _error_message(r: httpx.Response) -> str:
        try:
            err = r.json().get("error")
            if isinstance(err, dict):
                return str(err.get("message") or err)
            return str(err or r.text)[:500]
        except ValueError:
            return r.text[:500]

    def _chat(self, model: str, messages: List[dict], max_tokens: int, json_mode: bool,
              effort: Optional[str] = None) -> str:
        payload: dict = {"model": model, "messages": messages, "temperature": 0.1,
                         "max_tokens": min(max_tokens, self.max_tokens)}
        if effort and "gpt-oss" in model:  # reasoning models: map the agent's effort level
            payload["reasoning_effort"] = effort if effort in ("low", "medium", "high") else "medium"
        if json_mode:
            payload["response_format"] = {"type": "json_object"}
        data = self._post(payload)
        try:
            choice = data["choices"][0]
        except (KeyError, IndexError, TypeError) as e:
            raise LLMError(f"{self.label} returned an unexpected response.") from e
        finish = choice.get("finish_reason")
        if finish == "content_filter":
            raise LLMRefusal("The model declined to analyse this text.")
        if finish == "length":
            raise LLMError("Model output was cut off (token limit). The document may be too large for this model.")
        return (choice.get("message") or {}).get("content") or ""

    # ---- LLM protocol ----------------------------------------------------------------------

    def structured(self, *, system: str, content: Content, schema: Type[T], fast: bool = False,
                   effort: str = "medium", max_tokens: int = 16000) -> T:
        model = self.fast_model if fast else self.model
        messages = [
            {"role": "system", "content": system + schema_instructions(schema)},
            {"role": "user", "content": to_openai_content(content)},
        ]
        last_error = ""
        json_mode = self.json_mode
        for attempt in range(self.repair_attempts + 1):
            try:
                reply = self._chat(model, messages, max_tokens, json_mode, effort)
            except JSONModeError as e:
                # Strict JSON mode rejected the output: salvage the rejected text if possible,
                # otherwise fall through to the repair turn without strict mode.
                reply, json_mode = e.failed_generation, False
            try:
                return schema.model_validate_json(extract_json(reply))
            except (ValueError, ValidationError) as e:
                last_error = str(e)[:1500]
                messages += [
                    {"role": "assistant", "content": reply[:20000]},
                    {"role": "user", "content": "That reply was not valid against the schema:\n" + last_error
                        + "\nReturn the corrected JSON object only."},
                ]
        raise LLMError(f"{model} did not return valid {schema.__name__} JSON: {last_error[:300]}")

    def text(self, *, system: str, content: Content, max_tokens: int = 16000) -> str:
        has_image = isinstance(content, list) and any(b.get("type") == "image" for b in content)
        model = self.model
        if has_image:
            if not self.vision_model:
                raise LLMError(f"Screenshot reading needs a vision model; {self.label} has none configured. "
                               "Set TERMSENSE_VISION_MODEL, or copy the text and use Ctrl+Alt+C.")
            model = self.vision_model
        messages = [{"role": "system", "content": system},
                    {"role": "user", "content": to_openai_content(content)}]
        return self._chat(model, messages, max_tokens, json_mode=False)
