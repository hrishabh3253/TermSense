"""Checks the real ClaudeLLM wrapper builds valid requests, using a mocked HTTP transport (no network, no key)."""

import json

import anthropic
import httpx2
import pytest

from termsense.llm import ClaudeLLM, LLMRefusal
from termsense.models import ClassifierOutput, RiskOutput

SENT = []


def _response(payload: dict, stop_reason="end_turn"):
    def handler(request: httpx2.Request) -> httpx2.Response:
        SENT.append(json.loads(request.content))
        return httpx2.Response(200, json={
            "id": "msg_test", "type": "message", "role": "assistant", "model": SENT[-1]["model"],
            "content": [{"type": "text", "text": json.dumps(payload)}],
            "stop_reason": stop_reason, "stop_sequence": None,
            "usage": {"input_tokens": 10, "output_tokens": 10},
        })
    return handler


def make(handler):
    http = anthropic.DefaultHttpxClient(transport=httpx2.MockTransport(handler))
    return ClaudeLLM(anthropic.Anthropic(api_key="test", http_client=http, max_retries=0))


def test_fast_model_structured_request():
    SENT.clear()
    llm = make(_response({"tags": [{"clause_id": "C1", "categories": ["data_sharing"], "important": True}]}))
    out = llm.structured(system="s", content="[C1] We sell data.", schema=ClassifierOutput, fast=True, effort="low")
    assert out.tags[0].clause_id == "C1"
    body = SENT[-1]
    assert body["model"] == "claude-haiku-5-5"
    assert body["output_config"]["effort"] == "low"
    assert body["output_config"]["format"]["type"] == "json_schema"
    assert "fallbacks" not in body


def test_main_model_uses_refusal_fallbacks():
    SENT.clear()
    llm = make(_response({"findings": [], "document_type": "ToS", "service_name": "X"}))
    out = llm.structured(system="s", content="x", schema=RiskOutput)
    assert out.service_name == "X"
    assert SENT[-1]["model"] == "claude-opus-5-5"
    assert SENT[-1]["fallbacks"] == "default"


def test_refusal_raises():
    llm = make(_response({"tags": []}, stop_reason="refusal"))
    with pytest.raises(LLMRefusal):
        llm.structured(system="s", content="x", schema=ClassifierOutput, fast=True)
