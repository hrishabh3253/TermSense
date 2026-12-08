"""Cache, risk score, sharing, export, Q&A, compare, insights, limits — through the HTTP API (offline FakeLLM)."""

import json
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from termsense.compare import clause_diff, word_diff
from termsense.db import Database
from termsense.fake_llm import FakeLLM
from termsense.jobs import JobManager
from termsense.models import Clause
from termsense.qa import retrieve
from termsense.scoring import risk_score
from termsense.server import create_app

SAMPLE = (Path(__file__).parent.parent / "samples" / "sample_tos.txt").read_text(encoding="utf-8")
H = {"X-TermSense": "1"}


def make_client(tmp_path, **kw):
    db = Database(f"sqlite:///{(tmp_path / 't.db').as_posix()}")
    mgr = JobManager(llm=FakeLLM(), db=db, history_dir=tmp_path / "none", **kw)
    return TestClient(create_app(mgr)), mgr


@pytest.fixture
def client(tmp_path):
    return make_client(tmp_path)[0]


def wait(client, url):
    for _ in range(200):
        d = client.get(url).json()
        if d["status"] in ("done", "error"):
            return d
        time.sleep(0.03)
    raise AssertionError("did not finish")


def analyse(client, text=SAMPLE, title="Streamly"):
    r = client.post("/api/jobs", json={"text": text, "title": title}, headers=H)
    assert r.status_code == 200, r.text
    return wait(client, f"/api/jobs/{r.json()['id']}"), r.json()


def test_score_is_stored_and_sane(client):
    job, _ = analyse(client)
    assert job["status"] == "done"
    assert 60 <= job["score"] <= 100  # the sample is full of red flags
    assert job["report"]["score"] == job["score"]
    assert risk_score([]) == 0
    assert risk_score([{"severity": "green", "category": "other"}]) == 0


def test_same_document_is_served_from_cache(client):
    first, _ = analyse(client)
    second, created = analyse(client, title="Again")
    assert created["cached"] is True and second["cached"] is True
    assert second["report"]["stats"]["cached"] is True
    assert second["report"]["title"] == "Again"
    assert second["report"]["bullets"] == first["report"]["bullets"]


def test_share_link_round_trip_and_revoke(client):
    job, _ = analyse(client)
    r = client.post(f"/api/analyses/{job['id']}/share", json={"on": True}, headers=H).json()
    assert r["url"].endswith("/s/" + r["token"])
    shared = client.get(f"/api/shared/{r['token']}").json()
    assert shared["report"]["bullets"] and "source" not in shared
    client.post(f"/api/analyses/{job['id']}/share", json={"on": False}, headers=H)
    assert client.get(f"/api/shared/{r['token']}").status_code == 404


def test_markdown_export(client):
    job, _ = analyse(client)
    r = client.get(f"/api/analyses/{job['id']}/export.md")
    assert r.status_code == 200 and "attachment" in r.headers["content-disposition"]
    assert "## Red flags" in r.text and "Risk score" in r.text


def test_delete_analysis(client):
    job, _ = analyse(client)
    assert client.delete(f"/api/analyses/{job['id']}", headers=H).status_code == 200
    assert client.get(f"/api/jobs/{job['id']}").status_code == 404
    assert client.get("/api/history").json() == []


def test_ask_question_is_grounded_and_saved(client):
    job, _ = analyse(client)
    r = client.post(f"/api/analyses/{job['id']}/questions", json={"question": "Can I get a refund?"}, headers=H)
    assert r.status_code == 200, r.text
    ans = r.json()["answer"]
    assert ans["answerable"] and ans["verified"]
    assert ans["sources"] and "refund" in ans["sources"][0]["quote"].lower()
    hist = client.get(f"/api/analyses/{job['id']}/questions").json()
    assert hist[0]["question"] == "Can I get a refund?"


def test_retrieval_uses_everyday_synonyms():
    clauses = [Clause(id="C1", text="We collect your device identifiers."),
               Clause(id="C2", text="All fees are non-refundable, including for partially used periods."),
               Clause(id="C3", text="Disputes go to binding arbitration.")]
    assert retrieve(clauses, "can I get my money back?", k=1)[0].id == "C2"
    assert retrieve(clauses, "can I sue them in court?", k=1)[0].id == "C3"


def test_compare_versions_finds_changes(client):
    old, _ = analyse(client)
    new_text = SAMPLE.replace("All fees are non-refundable, including for partially used periods.",
                              "You can get a full refund within 14 days.")
    new, _ = analyse(client, text=new_text, title="Streamly v2")
    r = client.post("/api/compare", json={"a_id": old["id"], "b_id": new["id"]}, headers=H)
    assert r.status_code == 200, r.text
    c = wait(client, f"/api/compare/{r.json()['id']}")
    assert c["status"] == "done", c
    res = c["result"]
    assert res["mode"] == "versions" and not res["identical"]
    assert res["changes"] and res["dropped"] == 0  # every quote was found in the real clauses
    assert len(res["diff"]["changed"]) == 1
    ops = {op for op, _ in res["diff"]["changed"][0]["diff"]}
    assert {"del", "ins"} <= ops
    assert c["a"]["id"] == old["id"] and c["b"]["id"] == new["id"]


def test_identical_versions_need_no_llm(tmp_path):
    client, mgr = make_client(tmp_path)
    a, _ = analyse(client)
    b, _ = analyse(client, title="copy")  # cached copy, same clauses
    calls = len(mgr.llm.calls)
    cid = client.post("/api/compare", json={"a_id": a["id"], "b_id": b["id"]}, headers=H).json()["id"]
    c = wait(client, f"/api/compare/{cid}")
    assert c["result"]["identical"] is True
    assert len(mgr.llm.calls) == calls


def test_previous_version_link(client):
    old, _ = analyse(client)
    new, _ = analyse(client, text=SAMPLE.replace("48 hours", "7 days"), title="Streamly v2")
    assert new["previous_id"] == old["id"]


def test_word_diff_and_mode_detection():
    assert word_diff("a b c", "a x c") == [["eq", "a"], ["del", "b"], ["ins", "x"], ["eq", "c"]]
    a = [Clause(id="C1", text="Totally different text about cats and dogs.")]
    b = [Clause(id="C1", text="Unrelated words regarding spaceships and moons.")]
    assert clause_diff(a, b)["mode"] == "documents"


def test_insights(client):
    analyse(client)
    d = client.get("/api/insights").json()
    assert d["total"] == 1 and d["avg_score"] >= 60
    assert d["by_risk"]["red"] == 1
    assert d["top_red_topics"] and d["topics"]


def test_daily_limit(tmp_path):
    client, _ = make_client(tmp_path, daily_limit=1)
    analyse(client)
    r = client.post("/api/jobs", json={"text": SAMPLE.replace("Streamly", "Other"), "title": "x"}, headers=H)
    assert r.status_code == 429
    # identical document is still served from cache even at the limit
    assert client.post("/api/jobs", json={"text": SAMPLE, "title": "y"}, headers=H).status_code == 200


def test_legacy_json_history_is_imported(tmp_path):
    hist = tmp_path / "history"
    hist.mkdir()
    report = {"title": "Old", "source": "web", "document_type": "ToS", "service_name": "OldCo", "tldr": "t",
              "overall_risk": "yellow", "bullets": [{"severity": "yellow", "category": "other", "text": "x",
                                                     "clause_ids": ["C1"], "quote": "hello world"}],
              "clauses": [{"id": "C1", "text": "hello world"}], "stats": {}}
    (hist / "abcdefabcdef.json").write_text(json.dumps({"id": "abcdefabcdef", "title": "Old", "source": "web",
                                                         "created": 1.0, "report": report}), encoding="utf-8")
    db = Database(f"sqlite:///{(tmp_path / 't.db').as_posix()}")
    mgr = JobManager(llm=FakeLLM(), db=db, history_dir=hist)
    assert mgr.history()[0]["id"] == "abcdefabcdef"
    assert not hist.exists() and (tmp_path / "history-imported").exists()


def test_security_headers(client):
    r = client.get("/")
    assert "script-src 'self'" in r.headers["content-security-policy"]
    assert r.headers["x-frame-options"] == "DENY"


def test_compare_pasted_texts(client):
    old = (Path(__file__).parent.parent / "samples" / "compare_old.txt").read_text(encoding="utf-8")
    new = (Path(__file__).parent.parent / "samples" / "compare_new.txt").read_text(encoding="utf-8")
    assert client.get("/api/sample/compare").json()["a"]["text"] == old
    r = client.post("/api/compare/text", json={"a_text": old, "b_text": new, "a_title": "PV old", "b_title": "PV new"},
                    headers=H)
    assert r.status_code == 200, r.text
    c = wait(client, f"/api/compare/{r.json()['id']}")
    assert c["status"] == "done", c
    assert c["a"]["title"] == "PV old" and c["b"]["title"] == "PV new"
    assert c["result"]["mode"] == "versions" and c["result"]["changes"]
    assert len(client.get("/api/history").json()) == 2  # both pasted texts are saved as analyses


def test_compare_pasted_texts_validation_and_limit(tmp_path):
    client, _ = make_client(tmp_path, daily_limit=2)
    other = SAMPLE.replace("Streamly", "Otherly")
    bad = client.post("/api/compare/text", json={"a_text": SAMPLE, "b_text": SAMPLE}, headers=H)
    assert bad.status_code == 422
    assert client.post("/api/compare/text", json={"a_text": "too short", "b_text": SAMPLE}, headers=H).status_code == 422
    # two fresh analyses + the comparison = 3 actions > limit 2 -> refused before anything starts
    assert client.post("/api/compare/text", json={"a_text": SAMPLE, "b_text": other}, headers=H).status_code == 429
    assert client.get("/api/history").json() == []
