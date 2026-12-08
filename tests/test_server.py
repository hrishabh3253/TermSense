import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from termsense.db import Database
from termsense.fake_llm import FakeLLM
from termsense.jobs import JobManager
from termsense.server import create_app

SAMPLE = (Path(__file__).parent.parent / "samples" / "sample_tos.txt").read_text(encoding="utf-8")
H = {"X-TermSense": "1"}


@pytest.fixture
def client(tmp_path):
    db = Database(f"sqlite:///{(tmp_path / 't.db').as_posix()}")
    return TestClient(create_app(JobManager(llm=FakeLLM(), db=db, history_dir=tmp_path / "none")))


def wait(client, job_id):
    for _ in range(100):
        job = client.get(f"/api/jobs/{job_id}").json()
        if job["status"] in ("done", "error"):
            return job
        time.sleep(0.05)
    raise AssertionError("job did not finish")


def test_job_round_trip_and_history(client):
    r = client.post("/api/jobs", json={"text": SAMPLE, "title": "Streamly"}, headers=H)
    assert r.status_code == 200
    job = wait(client, r.json()["id"])
    assert job["status"] == "done"
    assert job["report"]["overall_risk"] == "red"
    hist = client.get("/api/history").json()
    assert hist[0]["id"] == job["id"]


def test_requires_custom_header(client):
    r = client.post("/api/jobs", json={"text": SAMPLE})
    assert r.status_code == 403


def test_websites_cannot_preflight(client):
    r = client.options("/api/jobs", headers={"Origin": "https://evil.example",
                                             "Access-Control-Request-Method": "POST",
                                             "Access-Control-Request-Headers": "x-termsense,content-type"})
    assert "access-control-allow-origin" not in {k.lower() for k in r.headers}


def test_extension_can_preflight(client):
    r = client.options("/api/jobs", headers={"Origin": "chrome-extension://abcdefghijklmnop",
                                             "Access-Control-Request-Method": "POST",
                                             "Access-Control-Request-Headers": "x-termsense,content-type"})
    assert r.headers.get("access-control-allow-origin") == "chrome-extension://abcdefghijklmnop"


def test_file_upload(client):
    files = {"file": ("terms.txt", SAMPLE.encode(), "text/plain")}
    r = client.post("/api/jobs/file", files=files, headers=H)
    assert r.status_code == 200
    assert wait(client, r.json()["id"])["status"] == "done"


def test_unsupported_upload(client):
    r = client.post("/api/jobs/file", files={"file": ("x.exe", b"MZ", "application/octet-stream")}, headers=H)
    assert r.status_code == 415


def test_error_is_reported(client):
    r = client.post("/api/jobs", json={"text": "too short"}, headers=H)
    job = wait(client, r.json()["id"])
    assert job["status"] == "error" and "Not enough text" in job["error"]


def test_bad_job_id(client):
    assert client.get("/api/jobs/../../etc").status_code == 404


def test_sample_endpoint(client):
    r = client.get("/api/sample")
    assert r.status_code == 200 and "Streamly" in r.json()["text"]
