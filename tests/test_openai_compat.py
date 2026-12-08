"""OpenAI-compatible backend (Groq, Cerebras, OpenRouter, Gemini, Ollama) against a mocked HTTP transport."""

import json
from pathlib import Path

import httpx
import pytest

from termsense import openai_compat
from termsense.fake_llm import FakeLLM
from termsense.llm import LLMError, LLMRefusal
from termsense.models import ClassifierOutput
from termsense.openai_compat import OpenAICompatLLM, extract_json
from termsense.pipeline import Pipeline

SAMPLE = (Path(__file__).parent.parent / "samples" / "sample_tos.txt").read_text(encoding="utf-8")
GOOD = {"tags": [{"clause_id": "C1", "categories": ["data_sharing"], "important": True}]}


def reply(content: str, finish="stop", status=200, headers=None):
    return httpx.Response(status, headers=headers or {}, json={
        "id": "x", "object": "chat.completion", "model": "m",
        "choices": [{"index": 0, "finish_reason": finish, "message": {"role": "assistant", "content": content}}],
    })


def make(responses, sent, **kw):
    queue = list(responses)

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append({"url": str(request.url), "auth": request.headers.get("authorization"),
                     "body": json.loads(request.content)})
        return queue.pop(0)

    kw.setdefault("max_retries", 2)
    return OpenAICompatLLM(base_url="https://api.groq.com/openai/v1", api_key="test-key",
                           model="big", fast_model="small", key_env="GROQ_API_KEY", provider_label="Groq",
                           http_client=httpx.Client(transport=httpx.MockTransport(handler)), **kw)


@pytest.fixture(autouse=True)
def no_sleep(monkeypatch):
    monkeypatch.setattr(openai_compat.time, "sleep", lambda s: None)


def test_request_shape_and_parse():
    sent = []
    llm = make([reply(json.dumps(GOOD))], sent)
    out = llm.structured(system="sys", content="[C1] We sell data.", schema=ClassifierOutput, fast=True)
    assert out.tags[0].clause_id == "C1"
    req = sent[0]
    assert req["url"] == "https://api.groq.com/openai/v1/chat/completions"
    assert req["auth"] == "Bearer test-key"
    assert req["body"]["model"] == "small"
    assert req["body"]["response_format"] == {"type": "json_object"}
    assert "JSON Schema" in req["body"]["messages"][0]["content"]


def test_fenced_json_and_main_model():
    sent = []
    llm = make([reply("Sure! Here it is:\n```json\n" + json.dumps(GOOD) + "\n```")], sent, json_mode=False)
    assert llm.structured(system="s", content="x", schema=ClassifierOutput).tags
    assert sent[0]["body"]["model"] == "big"
    assert "response_format" not in sent[0]["body"]


def test_invalid_json_gets_one_repair():
    sent = []
    bad = {"tags": [{"clause_id": "C1", "categories": ["Data Sharing"], "important": True}]}
    llm = make([reply(json.dumps(bad)), reply(json.dumps(GOOD))], sent)
    out = llm.structured(system="s", content="x", schema=ClassifierOutput)
    assert out.tags[0].categories[0].value == "data_sharing"
    assert len(sent) == 2
    assert "not valid" in sent[1]["body"]["messages"][-1]["content"]


def test_gives_up_after_repair():
    llm = make([reply("no json here"), reply("still none")], [])
    with pytest.raises(LLMError, match="valid ClassifierOutput"):
        llm.structured(system="s", content="x", schema=ClassifierOutput)


def test_rate_limit_retries_then_succeeds():
    sent = []
    llm = make([httpx.Response(429, headers={"retry-after": "1"}, json={"error": {"message": "slow down"}}),
                reply(json.dumps(GOOD))], sent)
    assert llm.structured(system="s", content="x", schema=ClassifierOutput).tags
    assert len(sent) == 2


def test_bad_key_message():
    llm = make([httpx.Response(401, json={"error": {"message": "Invalid API Key"}})], [])
    with pytest.raises(LLMError, match="GROQ_API_KEY"):
        llm.structured(system="s", content="x", schema=ClassifierOutput)


def test_truncation_and_filter():
    with pytest.raises(LLMError, match="cut off"):
        make([reply("{", finish="length")], []).structured(system="s", content="x", schema=ClassifierOutput)
    with pytest.raises(LLMRefusal):
        make([reply("", finish="content_filter")], []).structured(system="s", content="x", schema=ClassifierOutput)


def test_image_goes_to_vision_model_as_data_url():
    sent = []
    llm = make([reply("Terms text")], sent, vision_model="vision")
    img = [{"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": "AAAA"}},
           {"type": "text", "text": "read it"}]
    assert llm.text(system="ocr", content=img) == "Terms text"
    body = sent[0]["body"]
    assert body["model"] == "vision"
    assert body["messages"][1]["content"][0]["image_url"]["url"] == "data:image/png;base64,AAAA"


def test_image_without_vision_model_errors():
    llm = make([], [])
    with pytest.raises(LLMError, match="vision model"):
        llm.text(system="s", content=[{"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": "A"}}])


def test_extract_json():
    assert extract_json('blah {"a": {"b": 1}} trailing') == '{"a": {"b": 1}}'
    with pytest.raises(ValueError):
        extract_json("nothing")


def test_full_pipeline_through_openai_adapter():
    """Run the real pipeline end to end: a fake 'server' answers with FakeLLM's outputs as JSON."""
    fake = FakeLLM()

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        system, user = body["messages"][0]["content"], body["messages"][1]["content"]
        schema_name = _schema_for(system)
        out = fake.structured(system=system, content=user, schema=schema_name)
        return reply(out.model_dump_json())

    llm = OpenAICompatLLM(base_url="http://localhost:11434/v1", model="llama3.2",
                          http_client=httpx.Client(transport=httpx.MockTransport(handler)))
    report = Pipeline(llm).run(SAMPLE, title="Sample", source="test")
    assert report.bullets and report.overall_risk.value in ("red", "yellow", "green")


def _schema_for(system: str):
    from termsense import models

    for name in ("ClassifierOutput", "RiskOutput", "SimplifierOutput", "VerifierOutput"):
        cls = getattr(models, name)
        if json.dumps(cls.model_json_schema(), separators=(",", ":")) in system:
            return cls
    raise AssertionError("unknown schema")


def test_groq_json_validate_failed_is_recovered():
    """Groq returns 400 json_validate_failed for malformed JSON; we salvage failed_generation or retry."""
    sent = []
    err = httpx.Response(400, json={"error": {"message": "Failed to validate JSON. Please adjust your prompt.",
                                              "type": "invalid_request_error", "code": "json_validate_failed",
                                              "failed_generation": "```json\n" + json.dumps(GOOD) + "\n```"}})
    llm = make([err], sent)
    assert llm.structured(system="s", content="x", schema=ClassifierOutput).tags[0].clause_id == "C1"
    # no salvageable text -> repair turn sent without strict JSON mode
    sent2 = []
    err2 = httpx.Response(400, json={"error": {"message": "Failed to validate JSON.", "code": "json_validate_failed"}})
    llm2 = make([err2, reply(json.dumps(GOOD))], sent2)
    assert llm2.structured(system="s", content="x", schema=ClassifierOutput).tags
    assert "response_format" not in sent2[1]["body"]
