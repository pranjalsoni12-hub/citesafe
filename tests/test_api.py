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
        assert set(v) == {"verdict", "citation", "case_name", "reporter", "title", "claim", "actual_holding", "reason", "url"}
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


def test_cors_allows_local_production_and_vercel_previews_only(env):
    c = env[0]
    for origin in ("http://localhost:3000", "https://citesafe-omega.vercel.app",
                   "https://citesafe-git-feature-x-team.vercel.app"):
        ok = c.get("/api/health", headers={"Origin": origin})
        assert ok.headers["access-control-allow-origin"] == origin
    for origin in ("https://evil.example", "https://vercel.app.evil.example", "http://x.vercel.app"):
        bad = c.get("/api/health", headers={"Origin": origin})
        assert "access-control-allow-origin" not in bad.headers


# ---------- streaming ----------

def sse(response):
    """Parse an SSE body into (events, ping_count)."""
    events, pings = [], 0
    for block in response.text.split("\n\n"):
        block = block.strip()
        if block.startswith(":"):
            pings += block.count(": ping")
        elif block.startswith("data: "):
            events.append(json.loads(block[6:]))
    return events, pings


def test_stream_emits_progress_resolved_items_and_completion(env):
    r = env[0].post("/api/vet-stream", json={"text": BRIEF})
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/event-stream")
    assert r.headers["x-accel-buffering"] == "no"
    events, _ = sse(r)
    types = [e["type"] for e in events]
    assert types[0] == "progress" and events[0]["total"] == 3 and events[0]["current"] == 0
    assert types.count("citation_resolved") == 3 and types[-1] == "completed"
    assert sorted(e["current"] for e in events if e["type"] == "progress" and e["current"]) == [1, 2, 3]
    resolved = [e["data"] for e in events if e["type"] == "citation_resolved"]
    assert {v["verdict"] for v in resolved} == {"FABRICATED_PRECEDENT", "MISQUOTED_JUDGMENT", "VERIFIED_GOOD_LAW"}
    assert all({"case_name", "reporter", "claim", "reason", "url", "title"} <= set(v) for v in resolved)
    done = events[-1]
    assert done["total"] == 3 and (done["good_law"], done["misquoted"], done["fabricated"]) == (1, 1, 1)
    assert isinstance(done["score"], int) and done["unresolved"] == []


def test_stream_isolates_a_failing_citation_and_finishes(env):
    c, state = env

    def flaky(q):
        if "Maneka" in q:
            raise SearchUnavailable("429")
        if "Lalita" in q:
            raise RuntimeError("scrape exploded")  # not even a known error type
        return search(q)
    state["search_fn"] = flaky
    events, _ = sse(c.post("/api/vet-stream", json={"text": BRIEF}))
    types = [e["type"] for e in events]
    assert types.count("citation_unresolved") == 2 and types[-1] == "completed"
    assert {e["reason"] for e in events if e["type"] == "citation_unresolved"} == {
        "IndianKanoon lookup failed", "Unexpected error"}
    done = events[-1]
    assert done["fabricated"] == 1 and len(done["unresolved"]) == 2
    first = next(e for e in events if e["type"] == "citation_unresolved")
    assert first["case_name"] and "claim" in first          # enough to let a human correct and re-verify


def test_stream_extraction_outage_is_an_error_event_not_a_dropped_socket(env):
    c, state = env

    class Down(Client):
        def generate_content(self, **kw):
            raise TimeoutError("deadline")
    state["client"] = Down()
    events, _ = sse(c.post("/api/vet-stream", json={"text": "Nothing with a citation here."}))
    assert events[-1] == {"type": "error", "status": 503, "message": "API connection interrupted; please retry."}


def test_stream_sends_keepalive_pings_while_work_is_slow(env, monkeypatch):
    import time
    from src import vetstream
    c, state = env

    def slow(q):
        time.sleep(0.35)
        return search(q)
    state["search_fn"] = slow
    original = vetstream.stream_vet

    def fast_ping(text, deps, **kw):
        return original(text, deps, ping_s=0.05)
    monkeypatch.setattr(api, "stream_vet", fast_ping)
    events, pings = sse(c.post("/api/vet-stream", json={"text": BRIEF}))
    assert pings >= 2 and events[-1]["type"] == "completed"


def test_stream_validates_input_like_the_plain_endpoint(env):
    assert env[0].post("/api/vet-stream", json={"text": "  "}).status_code == 422


def test_citations_are_vetted_concurrently_but_within_the_limit(env, monkeypatch):
    import threading
    from src import vetstream
    c, state = env
    lock, now, peak = threading.Lock(), [0], [0]

    def counting(q):
        with lock:
            now[0] += 1
            peak[0] = max(peak[0], now[0])
        import time
        time.sleep(0.15)
        with lock:
            now[0] -= 1
        return search(q)
    state["search_fn"] = counting
    brief = " ".join(f"Claim {i}. Case{i} Ltd. v. Other{i}, (2020) {i} SCC {i}." for i in range(1, 7))
    original = vetstream.stream_vet
    monkeypatch.setattr(api, "stream_vet", lambda t, d, **kw: original(t, d, concurrency=3))
    events, _ = sse(c.post("/api/vet-stream", json={"text": brief}))
    assert events[-1]["type"] == "completed" and events[-1]["total"] == 6
    assert 2 <= peak[0] <= 3


# ---------- human-in-the-loop re-verification ----------

def test_recheck_a_corrected_citation_returns_a_verdict(env):
    c, _ = env
    r = c.post("/api/vet-citation", json={"case_name": "Maneka Gandhi v. Union of India",
                                          "reporter": "(1978) 1 SCC 248", "claim": "Liberty includes travel abroad."})
    d = r.json()
    assert r.status_code == 200 and d["status"] == "resolved"
    assert d["data"]["verdict"] == "VERIFIED_GOOD_LAW" and d["data"]["case_name"] == "Maneka Gandhi v. Union of India"


def test_recheck_reports_unresolved_and_validates(env):
    c, state = env
    state["search_fn"] = lambda q: (_ for _ in ()).throw(SearchUnavailable("429"))
    d = c.post("/api/vet-citation", json={"case_name": "A v. B", "claim": "x"}).json()
    assert d == {"status": "unresolved", "reason": "lookup", "name": "A v. B"}
    assert c.post("/api/vet-citation", json={"case_name": " ", "reporter": "", "claim": "x"}).status_code == 422


def test_fresh_recheck_bypasses_the_verdict_cache_but_normal_vetting_uses_it(env, monkeypatch):
    monkeypatch.setenv("CITESAFE_VERDICT_CACHE", "1")
    c, state = env
    body = {"case_name": "Maneka Gandhi v. Union of India", "reporter": "(1978) 1 SCC 248", "claim": "Liberty includes travel."}
    calls = []
    real = state["client"].generate_content

    def counting(**kw):
        calls.append(1)
        return real(**kw)
    state["client"].generate_content = counting
    c.post("/api/vet-citation", json={**body, "fresh": True})
    assert len(calls) == 1
    c.post("/api/vet-citation", json={**body, "fresh": False})   # served from the verdict cache
    assert len(calls) == 1
    c.post("/api/vet-citation", json={**body, "fresh": True})    # the human asked to verify again
    assert len(calls) == 2


def test_same_draft_twice_gives_identical_results(env, monkeypatch):
    monkeypatch.setenv("CITESAFE_VERDICT_CACHE", "1")
    c, state = env
    flip = {"n": 0}
    real = state["client"].generate_content

    def unstable(**kw):  # an LLM that disagrees with itself between runs
        flip["n"] += 1
        resp = real(**kw)
        if "Maneka" in kw["contents"] and flip["n"] > 2:
            resp = type("R", (), {"text": json.dumps({"holding_supported": False, "confidence": 0.5,
                                                      "notes": "flipped", "supporting_quote": "",
                                                      "actual_holding": ""})})()
        return resp
    state["client"].generate_content = unstable
    first = c.post("/api/vet", json={"text": BRIEF}).json()
    second = c.post("/api/vet", json={"text": BRIEF}).json()
    assert first["verdicts"] == second["verdicts"] and first["score"] == second["score"]
