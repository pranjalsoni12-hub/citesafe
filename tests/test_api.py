import json

import pytest
from fastapi.testclient import TestClient

import api
from src import db
from src.retriever import SearchUnavailable

LALITA = {"href": "https://indiankanoon.org/doc/10239019/",
          "title": "Lalita Kumari vs Govt.Of U.P.& Ors on 12 November, 2013", "body": "FIR registration is mandatory."}
MANEKA = {"href": "https://indiankanoon.org/doc/1031794/", "title": "Maneka Gandhi vs Union Of India",
          "body": "Liberty includes travel."}
BRIEF = ("The police may refuse to register an FIR. Lalita Kumari v. Govt. of U.P., (2014) 2 SCC 1. "
         "Liberty includes travel abroad. Maneka Gandhi v. Union of India, (1978) 1 SCC 248. "
         "Delay is condonable up to 180 days. Dhanraj Bearings Ltd. v. Mohan Lal Kapoor, 2022:DHC:91234.")


class Client:
    def __init__(self):
        self.models = self

    def generate_content(self, **kw):
        if kw["contents"].startswith("Extract every"):
            return type("R", (), {"text": "[]"})()
        lalita = "Lalita" in kw["contents"]
        j = {"holding_supported": not lalita, "confidence": 0.9, "notes": "Contradicts the claim.",
             "supporting_quote": "", "actual_holding": "Registration under Section 154 is mandatory."}
        return type("R", (), {"text": json.dumps(j)})()


def search(q):
    if "Lalita" in q:
        return [LALITA]
    return [MANEKA] if "Maneka" in q else []


@pytest.fixture
def env(tmp_path):
    state = {"client": Client(), "search_fn": search, "db_path": tmp_path / "api.db"}
    api.app.dependency_overrides[api.get_deps] = lambda: state
    yield TestClient(api.app), state
    api.app.dependency_overrides.clear()


def test_health(env):
    r = env[0].get("/api/health")
    assert r.status_code == 200 and r.json() == {"status": "ok", "version": "1.0.0"}


def test_vet_json_schema_counts_and_order(env):
    r = env[0].post("/api/vet", json={"text": BRIEF})
    assert r.status_code == 200
    d = r.json()
    assert set(d) == {"score", "counts", "verdicts", "unresolved"}
    assert isinstance(d["score"], int) and d["unresolved"] == []
    assert d["counts"] == {"verified": 1, "misquoted": 1, "fabricated": 1}
    assert [v["verdict"] for v in d["verdicts"]] == [
        "FABRICATED_PRECEDENT", "MISQUOTED_JUDGMENT", "VERIFIED_GOOD_LAW"]
    for v in d["verdicts"]:
        assert set(v) == {"verdict", "citation", "title", "claim", "actual_holding", "reason", "url"}
        assert v["reason"] and v["citation"]
    fab, mis, ver = d["verdicts"]
    assert fab["url"] is None and "IndianKanoon" in fab["reason"]
    assert mis["url"] == LALITA["href"] and mis["actual_holding"].startswith("Registration")
    assert ver["url"] == MANEKA["href"]


def test_vet_txt_upload(env):
    r = env[0].post("/api/vet", files={"file": ("brief.txt", BRIEF.encode(), "text/plain")})
    assert r.status_code == 200 and sum(r.json()["counts"].values()) == 3


def test_vet_rejects_bad_input(env):
    c = env[0]
    assert c.post("/api/vet", files={"file": ("brief.exe", b"x", "application/octet-stream")}).status_code == 400
    assert c.post("/api/vet", json={"text": "   "}).status_code == 422
    assert c.post("/api/vet", json={"nope": 1}).status_code == 422
    assert c.post("/api/vet", content=b"not json", headers={"content-type": "application/json"}).status_code == 422
    assert c.post("/api/vet", json={"text": "x" * 300_001}).status_code == 413
    assert c.post("/api/vet", files={"other": ("a.txt", b"x")}).status_code == 422


def test_unresolved_citations_get_no_verdict(env):
    c, state = env

    def flaky(q):
        if "Maneka" in q:
            raise SearchUnavailable("RatelimitException")
        return search(q)
    state["search_fn"] = flaky
    d = c.post("/api/vet", json={"text": BRIEF}).json()
    assert d["unresolved"] == ["Maneka Gandhi v. Union of India"]
    assert d["counts"]["verified"] == 0 and len(d["verdicts"]) == 2


def test_extraction_outage_is_503(env):
    c, state = env

    class Down(Client):
        def generate_content(self, **kw):
            raise TimeoutError("deadline")
    state["client"] = Down()
    r = c.post("/api/vet", json={"text": "Nothing with a citation here."})
    assert r.status_code == 503 and "retry" in r.json()["detail"]


def test_contact_saves_inquiry(env):
    c, state = env
    r = c.post("/api/contact", json={"name": " Asha ", "email": "asha@example.test", "message": "Hello"})
    assert r.status_code == 201 and r.json() == {"status": "received"}
    rows = db.list_inquiries(state["db_path"])
    assert len(rows) == 1 and rows[0]["name"] == "Asha" and rows[0]["message"] == "Hello"


@pytest.mark.parametrize("body", [
    {"name": "A", "email": "bad", "message": "m"},
    {"name": " ", "email": "a@b.co", "message": "m"},
    {"name": "A", "email": "a@b.co", "message": "  "},
    {"name": "A", "email": "a@b.co"},
    {"name": "A", "email": "a@b.co", "message": "m" * 5001},
])
def test_contact_validation(env, body):
    c, state = env
    db.init_db(state["db_path"])
    assert c.post("/api/contact", json=body).status_code == 422
    assert db.list_inquiries(state["db_path"]) == []


def test_cors_allows_only_the_local_frontend(env):
    c = env[0]
    ok = c.get("/api/health", headers={"Origin": "http://localhost:3000"})
    assert ok.headers["access-control-allow-origin"] == "http://localhost:3000"
    bad = c.get("/api/health", headers={"Origin": "https://evil.example"})
    assert "access-control-allow-origin" not in bad.headers
