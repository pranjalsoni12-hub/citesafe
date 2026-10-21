import json
import sqlite3
import time

import pytest
from fastapi.testclient import TestClient
from pypdf import PdfReader
import io

import api
from src import auth, db, memory, runs, userdb, vetstream
from src.auth import AuthError
from src.retriever import SearchUnavailable

LALITA = {"href": "https://indiankanoon.org/doc/10239019/",
          "title": "Lalita Kumari vs Govt.Of U.P.& Ors on 12 November, 2013", "body": "FIR registration is mandatory."}
MANEKA = {"href": "https://indiankanoon.org/doc/1031794/", "title": "Maneka Gandhi vs Union Of India",
          "body": "Liberty includes travel."}
BRIEF = ("The police may refuse to register an FIR. Lalita Kumari v. Govt. of U.P., (2014) 2 SCC 1. "
         "Liberty includes travel abroad. Maneka Gandhi v. Union of India, (1978) 1 SCC 248. "
         "Delay is condonable up to 180 days. Dhanraj Bearings Ltd. v. Mohan Lal Kapoor, 2022:DHC:91234.")
from tests._fakes import accusing  # noqa: E402
ADMIN = "pranjalsoni12@gmail.com"
ALICE, BOB = "alice@example.test", "bob@example.test"


class Client:
    def __init__(self):
        self.models = self

    def generate_content(self, **kw):
        if kw["contents"].startswith("Extract every"):
            return type("R", (), {"text": "[]"})()
        lalita = "Lalita" in kw["contents"]
        j = {"holding_supported": not lalita, "confidence": 0.9, "notes": "Contradicts the claim.",
             "supporting_quote": "", "actual_holding": "Registration under Section 154 is mandatory."}
        if lalita:
            j = accusing(kw["contents"], j)
        return type("R", (), {"text": json.dumps(j)})()


def search(q):
    if "Lalita" in q:
        return [LALITA]
    return [MANEKA] if "Maneka" in q else []


def fake_google(credential: str):
    """credential = '<email>:<anything>'; 'unverified:' simulates a failed Google check."""
    email = credential.split(":")[0]
    if email == "unverified":
        raise AuthError("Your Google email address is not verified.")
    return {"email": email, "name": email.split("@")[0].title()}


@pytest.fixture
def env(tmp_path):
    state = {"client": Client(), "search_fn": search, "db_path": tmp_path / "api.db"}
    api.app.dependency_overrides[api.get_deps] = lambda: state
    api.app.dependency_overrides[api.get_google_verifier] = lambda: fake_google
    with TestClient(api.app) as c:  # one event loop for the whole test: background runs keep running
        yield c, state
    api.app.dependency_overrides.clear()


def login(c, email):
    r = c.post("/api/auth/google", json={"credential": f"{email}:" + "x" * 20})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def sse(response):
    events, pings = [], 0
    for block in response.text.split("\n\n"):
        block = block.strip()
        if block.startswith(":"):
            pings += block.count(": ping")
        elif block.startswith("data: "):
            events.append(json.loads(block[6:]))
    return events, pings


def stream(c, headers, text=BRIEF):
    events, pings = sse(c.post("/api/vet-stream", json={"text": text}, headers=headers))
    return events, pings


def brief_of(n):
    return " ".join(f"Claim {i}. Case{i} Ltd. v. Other{i}, (2020) {i} SCC {i}." for i in range(1, n + 1))


def wait_for(c, headers, run_id, status="completed", timeout=10):
    end = time.time() + timeout
    while time.time() < end:
        r = c.get(f"/api/history/{run_id}", headers=headers).json()
        if r["status"] == status:
            return r
        time.sleep(0.05)
    raise AssertionError("run did not reach " + status)


# ---------- authentication ----------

def test_health_is_public_and_names_its_build(env, monkeypatch):
    monkeypatch.delenv("RAILWAY_GIT_COMMIT_SHA", raising=False)
    assert env[0].get("/api/health").json() == {"status": "ok", "version": api.VERSION, "commit": None}
    monkeypatch.setenv("RAILWAY_GIT_COMMIT_SHA", "6a428601234567")
    assert env[0].get("/api/health").json()["commit"] == "6a42860"   # the footer compares this with the web build


@pytest.mark.parametrize("method,path", [
    ("post", "/api/vet"), ("post", "/api/vet-stream"), ("post", "/api/vet-citation"), ("get", "/api/me"),
    ("get", "/api/history"), ("get", "/api/history/abc"), ("delete", "/api/history/abc"),
    ("get", "/api/runs/abc/pdf"), ("get", "/api/me/insights"), ("delete", "/api/me/memory")])
def test_every_protected_route_requires_a_token(env, method, path):
    c, _ = env
    kw = {"json": {"text": BRIEF}} if method == "post" else {}
    assert getattr(c, method)(path, **kw).status_code == 401
    assert getattr(c, method)(path, headers={"Authorization": "Bearer not-a-token"}, **kw).status_code == 401


def test_expired_and_foreign_signed_tokens_are_rejected(env):
    import jwt
    c, _ = env
    expired = jwt.encode({"sub": ALICE, "iss": "citesafe", "exp": int(time.time()) - 5}, auth.session_secret(), "HS256")
    foreign = jwt.encode({"sub": ALICE, "iss": "citesafe", "exp": int(time.time()) + 500}, "other-secret", "HS256")
    for t in (expired, foreign):
        assert c.get("/api/me", headers={"Authorization": f"Bearer {t}"}).status_code == 401


def test_login_grants_one_trial_unit_and_never_trusts_a_typed_admin_email(env):
    c, _ = env
    h = login(c, ALICE)
    me = c.get("/api/me", headers=h).json()
    assert me == {"email": ALICE, "name": "Alice", "is_admin": False, "units_left": 1, "units_total": 1}
    r = c.post("/api/auth/google", json={"credential": "unverified:" + "x" * 20})
    assert r.status_code == 401  # a failed Google check never yields a token, whatever email was claimed


def test_admin_is_unlimited(env):
    c, _ = env
    h = login(c, ADMIN)
    me = c.get("/api/me", headers=h).json()
    assert me["is_admin"] and me["units_left"] is None and me["units_total"] is None


def test_login_is_rate_limited(env):
    c, _ = env
    codes = [c.post("/api/auth/google", json={"credential": f"u{i}@example.test:" + "x" * 20}).status_code
             for i in range(22)]
    assert codes[:20] == [200] * 20 and codes[-1] == 429


# ---------- quota ----------

@pytest.mark.parametrize("n,units", [(0, 0), (1, 1), (10, 1), (11, 2), (20, 2), (21, 3), (30, 3)])
def test_draft_units_are_ceil_of_citations_over_ten(n, units):
    assert userdb.units_for(n) == units


def test_a_trial_user_vets_one_small_brief_then_is_stopped(env):
    c, _ = env
    h = login(c, ALICE)
    ev, _ = stream(c, h)
    assert ev[0]["type"] == "run_started" and ev[0]["units_charged"] == 1 and ev[0]["units_left"] == 0
    assert ev[-1]["type"] == "completed"
    again, _ = stream(c, h)
    assert again == [{"type": "quota_exceeded", "needed": 1, "available": 0, "citations": 3}]


def test_too_few_units_spends_nothing_and_starts_no_work(env):
    c, state = env
    h = login(c, ALICE)
    calls = []
    state["search_fn"] = lambda q: calls.append(q) or []
    ev, _ = stream(c, h, brief_of(20))
    assert ev == [{"type": "quota_exceeded", "needed": 2, "available": 1, "citations": 20}]
    assert calls == [] and c.get("/api/me", headers=h).json()["units_left"] == 1
    assert c.get("/api/history", headers=h).json()["runs"] == []
    r = c.post("/api/vet", json={"text": brief_of(20)}, headers=h)
    assert r.status_code == 402 and r.json()["detail"]["needed"] == 2


def test_eleven_citations_cost_two_units(env, monkeypatch):
    monkeypatch.setenv("CITESAFE_TRIAL_UNITS", "5")
    c, _ = env
    h = login(c, ALICE)
    ev, _ = stream(c, h, brief_of(11))
    assert ev[0]["units_charged"] == 2 and ev[0]["units_left"] == 3


def test_admin_runs_any_size_without_charge(env):
    c, _ = env
    h = login(c, ADMIN)
    ev, _ = stream(c, h, brief_of(20))
    assert ev[0]["units_charged"] == 0 and ev[0]["units_left"] is None and ev[-1]["total"] == 20


def test_safety_cap_guards_ordinary_accounts_but_admin_has_none(env, monkeypatch):
    monkeypatch.setattr(userdb, "MAX_CITATIONS", 5)
    c, _ = env
    ev, _ = stream(c, login(c, ADMIN), brief_of(6))
    assert ev[-1]["type"] == "completed" and ev[-1]["total"] == 6          # admin: no cap at all
    ev, _ = stream(c, login(c, ALICE), brief_of(6))
    assert ev[-1]["type"] == "error" and ev[-1]["status"] == 413           # ordinary account: abuse guard


def test_eleven_unique_citations_cost_a_paid_user_two_briefs():
    from src.userdb import units_for
    assert units_for(10) == 1 and units_for(11) == 2 and units_for(20) == 2 and units_for(21) == 3


def test_concurrent_reservations_never_overdraw(tmp_path):
    import threading
    path = tmp_path / "q.db"
    db.init_db(path)
    userdb.get_or_create_user(ALICE, "A", path)           # 1 trial unit
    wins = []
    threads = [threading.Thread(target=lambda: wins.append(userdb.reserve_units(ALICE, 1, path))) for _ in range(12)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert wins.count(True) == 1 and userdb.units_available(ALICE, path) == 0


def test_units_are_refunded_when_nothing_could_be_checked(env):
    c, state = env
    h = login(c, ALICE)

    def down(q):
        raise SearchUnavailable("429")
    state["search_fn"] = down
    ev, _ = stream(c, h)
    done = ev[-1]
    assert done["type"] == "completed" and done["unresolved"] and done["good_law"] == done["fabricated"] == 0
    assert c.get("/api/me", headers=h).json()["units_left"] == 1


def test_extraction_outage_is_an_error_event_and_costs_nothing(env):
    c, state = env

    class Down(Client):
        def generate_content(self, **kw):
            raise TimeoutError("deadline")
    state["client"] = Down()
    h = login(c, ALICE)
    ev, _ = stream(c, h, "Nothing with a citation here.")
    assert ev[-1] == {"type": "error", "status": 503, "message": "API connection interrupted; please retry."}
    assert c.get("/api/me", headers=h).json()["units_left"] == 1


def test_no_citations_means_no_charge_and_no_saved_run(env):
    c, _ = env
    h = login(c, ALICE)
    ev, _ = stream(c, h, "Nothing with a citation here.")
    assert ev[-1]["type"] == "completed" and ev[-1]["total"] == 0 and ev[-1]["run_id"] is None
    assert c.get("/api/me", headers=h).json()["units_left"] == 1


# ---------- streaming ----------

def test_stream_emits_run_progress_items_and_completion(env):
    c, _ = env
    h = login(c, ALICE)
    r = c.post("/api/vet-stream", json={"text": BRIEF}, headers=h)
    assert r.headers["content-type"].startswith("text/event-stream") and r.headers["x-accel-buffering"] == "no"
    ev, _ = sse(r)
    types = [e["type"] for e in ev]
    assert types[:3] == ["run_started", "authorities", "progress"] and ev[2]["total"] == 3
    assert types.count("citation_resolved") == 3 and types[-1] == "completed"
    resolved = [e["data"] for e in ev if e["type"] == "citation_resolved"]
    assert {v["verdict"] for v in resolved} == {"FABRICATED_PRECEDENT", "MISQUOTED_JUDGMENT", "VERIFIED_GOOD_LAW"}
    assert all({"id", "case_name", "reporter", "claim", "reason", "url", "title", "court"} <= set(v) for v in resolved)
    done = ev[-1]
    assert done["total"] == 3 and (done["good_law"], done["misquoted"], done["fabricated"]) == (1, 1, 1)
    assert isinstance(done["score"], int) and done["unresolved"] == [] and done["run_id"] == ev[0]["run_id"]


def test_stream_isolates_failing_citations_and_finishes(env):
    c, state = env

    def flaky(q):
        if "Maneka" in q:
            raise SearchUnavailable("429")
        if "Lalita" in q:
            raise RuntimeError("scrape exploded")
        return search(q)
    state["search_fn"] = flaky
    ev, _ = stream(c, login(c, ALICE))
    types = [e["type"] for e in ev]
    assert types.count("citation_unresolved") == 2 and types[-1] == "completed"
    assert {e["reason"] for e in ev if e["type"] == "citation_unresolved"} == {
        "IndianKanoon lookup failed", "Unexpected error"}
    first = next(e for e in ev if e["type"] == "citation_unresolved")
    assert first["id"] and first["case_name"] and "claim" in first   # enough for a human to correct and retry


def test_stream_sends_keepalive_pings_while_work_is_slow(env, monkeypatch):
    c, state = env

    def slow(q):
        time.sleep(0.35)
        return search(q)
    state["search_fn"] = slow
    monkeypatch.setattr(api, "PING_S", 0.05)
    ev, pings = stream(c, login(c, ALICE))
    assert pings >= 2 and ev[-1]["type"] == "completed"


def test_citations_run_concurrently_within_the_limit(env, monkeypatch):
    import threading
    c, state = env
    lock, now, peak = threading.Lock(), [0], [0]

    def counting(q):
        with lock:
            now[0] += 1
            peak[0] = max(peak[0], now[0])
        time.sleep(0.15)
        with lock:
            now[0] -= 1
        return search(q)
    state["search_fn"] = counting
    monkeypatch.setattr(vetstream, "CONCURRENCY", 3)
    ev, _ = stream(c, login(c, ADMIN), brief_of(6))
    assert ev[-1]["type"] == "completed" and ev[-1]["total"] == 6 and 2 <= peak[0] <= 3


def test_stream_validates_input(env):
    c, _ = env
    assert c.post("/api/vet-stream", json={"text": "  "}, headers=login(c, ALICE)).status_code == 422


def test_plain_vet_endpoint_returns_the_stored_run(env):
    c, _ = env
    h = login(c, ALICE)
    d = c.post("/api/vet", json={"text": BRIEF}, headers=h).json()
    assert d["counts"] == {"verified": 1, "misquoted": 1, "fabricated": 1} and d["run_id"]
    assert [v["verdict"] for v in d["verdicts"]] == ["FABRICATED_PRECEDENT", "MISQUOTED_JUDGMENT", "VERIFIED_GOOD_LAW"]
    assert d["unresolved"] == [] and isinstance(d["score"], int)


def test_vet_txt_upload(env):
    c, _ = env
    r = c.post("/api/vet", files={"file": ("brief.txt", BRIEF.encode(), "text/plain")}, headers=login(c, ALICE))
    assert r.status_code == 200 and sum(r.json()["counts"].values()) == 3


def test_vet_rejects_bad_input(env):
    c, _ = env
    h = login(c, ADMIN)
    assert c.post("/api/vet", files={"file": ("brief.exe", b"x", "application/octet-stream")}, headers=h).status_code == 400
    assert c.post("/api/vet", json={"text": "   "}, headers=h).status_code == 422
    assert c.post("/api/vet", json={"nope": 1}, headers=h).status_code == 422
    assert c.post("/api/vet", json={"text": "x" * 300_001}, headers=h).status_code == 413


# ---------- history, persistence and encryption ----------

def test_history_lists_and_loads_runs_and_hides_them_from_other_users(env):
    c, _ = env
    a, b = login(c, ALICE), login(c, BOB)
    run_id = stream(c, a)[0][0]["run_id"]
    listing = c.get("/api/history", headers=a).json()["runs"]
    assert len(listing) == 1 and listing[0]["run_id"] == run_id and listing[0]["status"] == "completed"
    assert listing[0]["title"].startswith("The police may refuse") and listing[0]["counts"]["fabricated"] == 1
    full = c.get(f"/api/history/{run_id}", headers=a).json()
    assert len(full["verdicts"]) == 3 and full["summary"]["score"] == listing[0]["score"]
    assert c.get(f"/api/history/{run_id}", headers=b).status_code == 404
    assert c.get("/api/history", headers=b).json()["runs"] == []
    assert c.delete(f"/api/history/{run_id}", headers=b).status_code == 404
    assert c.delete(f"/api/history/{run_id}", headers=a).status_code == 200
    assert c.get(f"/api/history/{run_id}", headers=a).status_code == 404


def test_a_run_survives_the_connection_dropping(env):
    c, state = env
    h = login(c, ALICE)

    def slow(q):
        time.sleep(0.2)
        return search(q)
    state["search_fn"] = slow
    with c.stream("POST", "/api/vet-stream", json={"text": BRIEF}, headers=h) as r:
        for line in r.iter_lines():
            if line.startswith("data:") and "run_started" in line:
                run_id = json.loads(line[6:])["run_id"]
                break                                   # the browser "refreshes": connection closed early
    run = wait_for(c, h, run_id)
    assert len(run["verdicts"]) == 3 and run["summary"]["score"] is not None


def test_stored_briefs_and_results_are_encrypted_at_rest(env, tmp_path):
    c, state = env
    h = login(c, ALICE)
    run_id = stream(c, h)[0][0]["run_id"]
    blob = b"".join(p.read_bytes() for p in tmp_path.iterdir() if p.name.startswith("api.db"))
    # Nothing from the user's brief or the results is readable. (The shared precedent cache holds public
    # judgment names/text keyed by case, not by user, so a landmark case name can appear there.)
    for secret in (b"Dhanraj", b"police may refuse", b"travel abroad", b"Registration under Section 154",
                   b"Contradicts the claim"):
        assert secret not in blob
    assert userdb.get_source(run_id, ALICE, state["db_path"])["text"] == BRIEF       # but the owner can read it


def test_ciphertext_is_bound_to_its_owner_and_run(env):
    c, state = env
    run_id = stream(c, login(c, ALICE))[0][0]["run_id"]
    conn = sqlite3.connect(state["db_path"])
    conn.execute("UPDATE runs SET user_email = ? WHERE run_id = ?", (BOB, run_id))   # move the row to Bob
    conn.commit()
    conn.close()
    from src.crypto import CryptoError
    with pytest.raises(CryptoError):
        userdb.get_run(run_id, BOB, state["db_path"])


def test_stale_running_runs_are_interrupted_and_refunded_at_startup(tmp_path):
    path = tmp_path / "s.db"
    db.init_db(path)
    userdb.get_or_create_user(ALICE, "A", path)
    assert userdb.reserve_units(ALICE, 1, path)
    run_id = userdb.create_run(ALICE, "brief", "t", 3, 1, None, path)
    assert userdb.interrupt_stale_runs(path) == 1
    assert userdb.get_run(run_id, ALICE, path)["status"] == "interrupted"
    assert userdb.units_available(ALICE, path) == 1


# ---------- human recheck ----------

def test_recheck_a_corrected_citation_updates_the_stored_run(env):
    c, state = env
    h = login(c, ADMIN)
    brief = "Delay is condonable. Menaka Gandhi v. Union of India, (1978) 1 SCC 248."   # typo in the name
    ev, _ = stream(c, h, brief)
    run_id = ev[0]["run_id"]
    item = next(e["data"] for e in ev if e["type"] == "citation_resolved")
    assert item["verdict"] == "FABRICATED_PRECEDENT"
    before = c.get(f"/api/history/{run_id}", headers=h).json()
    r = c.post("/api/vet-citation", headers=h, json={
        "case_name": "Maneka Gandhi v. Union of India", "reporter": item["reporter"], "claim": "Liberty includes travel.",
        "run_id": run_id, "citation_id": item["id"]}).json()
    assert r["status"] == "resolved" and r["data"]["verdict"] == "VERIFIED_GOOD_LAW"
    assert r["summary"]["score"] == 100 and before["summary"]["score"] == 0
    after = c.get(f"/api/history/{run_id}", headers=h).json()
    assert [v["verdict"] for v in after["verdicts"]] == ["VERIFIED_GOOD_LAW"] and after["counts"]["good"] == 1
    assert after["rechecks"] == 1


def test_an_unresolved_citation_can_be_rechecked_into_a_verdict(env):
    c, state = env
    h = login(c, ADMIN)
    flaky = {"on": True}
    state["search_fn"] = lambda q: (_ for _ in ()).throw(SearchUnavailable("429")) if flaky["on"] else search(q)
    ev, _ = stream(c, h, "Liberty includes travel. Maneka Gandhi v. Union of India, (1978) 1 SCC 248.")
    run_id = ev[0]["run_id"]
    u = next(e for e in ev if e["type"] == "citation_unresolved")
    flaky["on"] = False
    r = c.post("/api/vet-citation", headers=h, json={"case_name": u["case_name"], "reporter": u["reporter"],
                                                      "claim": u["claim"], "run_id": run_id, "citation_id": u["id"]}).json()
    assert r["status"] == "resolved"
    run = c.get(f"/api/history/{run_id}", headers=h).json()
    assert run["unresolved"] == [] and len(run["verdicts"]) == 1


def test_rechecks_are_limited_per_run_and_need_an_owned_run(env):
    c, _ = env
    h, other = login(c, ADMIN), login(c, ALICE)
    ev, _ = stream(c, h, "Liberty includes travel. Maneka Gandhi v. Union of India, (1978) 1 SCC 248.")
    run_id, item = ev[0]["run_id"], next(e["data"] for e in ev if e["type"] == "citation_resolved")
    body = {"case_name": "Maneka Gandhi v. Union of India", "claim": "x", "run_id": run_id, "citation_id": item["id"]}
    assert c.post("/api/vet-citation", headers=other, json=body).status_code == 404
    codes = [c.post("/api/vet-citation", headers=h, json=body).status_code for _ in range(11)]
    assert codes[:10] == [200] * 10 and codes[10] == 429


def test_standalone_recheck_validates_and_reports_unresolved(env):
    c, state = env
    h = login(c, ALICE)
    assert c.post("/api/vet-citation", headers=h, json={"case_name": " ", "reporter": "", "claim": "x"}).status_code == 422
    state["search_fn"] = lambda q: (_ for _ in ()).throw(SearchUnavailable("429"))
    d = c.post("/api/vet-citation", headers=h, json={"case_name": "A v. B", "claim": "x"}).json()
    assert d == {"status": "unresolved", "reason": "lookup", "name": "A v. B"}


def test_same_draft_twice_gives_identical_results(env, monkeypatch):
    monkeypatch.setenv("CITESAFE_VERDICT_CACHE", "1")
    c, state = env
    h = login(c, ADMIN)
    flip = {"n": 0}
    real = state["client"].generate_content

    def unstable(**kw):  # an LLM that disagrees with itself between runs
        flip["n"] += 1
        resp = real(**kw)
        if "Maneka" in kw["contents"] and flip["n"] > 2:
            resp = type("R", (), {"text": json.dumps(accusing(kw["contents"], {"holding_supported": False, "confidence": 0.5, "notes": "flipped",
                                                                               "supporting_quote": "", "actual_holding": ""}))})()
        return resp
    state["client"].generate_content = unstable
    first = c.post("/api/vet", json={"text": BRIEF}, headers=h).json()
    second = c.post("/api/vet", json={"text": BRIEF}, headers=h).json()
    assert first["verdicts"] == second["verdicts"] and first["score"] == second["score"]


# ---------- PDF ----------

def test_pdf_report_is_a_court_style_index(env):
    c, _ = env
    h = login(c, ALICE)
    run_id = stream(c, h)[0][0]["run_id"]
    r = c.get(f"/api/runs/{run_id}/pdf", headers=h)
    assert r.status_code == 200 and r.headers["content-type"] == "application/pdf"
    assert "attachment" in r.headers["content-disposition"] and r.content.startswith(b"%PDF")
    text = "\n".join(p.extract_text() for p in PdfReader(io.BytesIO(r.content)).pages)
    for needle in ("Citation Verification Report", "Table of Authorities", "Lalita Kumari", "Maneka Gandhi",
                   "Fabricated Precedent", "Misquoted Judgment", "Verified Good Law", "CLAIMED IN BRIEF",
                   "COURT RATIO / HOLDING", "Registration under Section 154", "CiteSafe Verification Seal",
                   "IndianKanoon", "Automated Verification Audit", "Later treatment", "/100", "Total citations checked: 3 of 3"):
        assert needle in text, needle
    links = [a["/A"]["/URI"] for p in PdfReader(io.BytesIO(r.content)).pages for a in (p.get("/Annots") or [])
             if "/A" in a.get_object() and "/URI" in a.get_object()["/A"]]
    assert any("indiankanoon.org/doc/10239019" in u for u in links)


def test_pdf_is_private_and_not_available_while_running(env):
    c, _ = env
    a, b = login(c, ALICE), login(c, BOB)
    run_id = stream(c, a)[0][0]["run_id"]
    assert c.get(f"/api/runs/{run_id}/pdf", headers=b).status_code == 404
    assert c.get("/api/runs/nope/pdf", headers=a).status_code == 404


# ---------- Mem0 ----------

def test_memory_stores_derived_facts_only(env, fake_memory):
    c, _ = env
    h = login(c, ALICE)
    ev, _ = stream(c, h, "Delay is condonable up to 180 days. " + BRIEF + " Writ petition under Article 226.")
    deadline = time.time() + 5
    while not fake_memory.added and time.time() < deadline:
        time.sleep(0.05)
    assert len(fake_memory.added) == 1
    m = fake_memory.added[0]
    assert m["user_id"] == ALICE and m["infer"] is False
    assert "a writ petition" in m["text"] and "3 citations" in m["text"]
    assert "Maneka Gandhi" in m["text"] and "Dhanraj" in m["text"]
    for forbidden in ("police may refuse", "Liberty includes travel", "condonable"):   # brief text and claims
        assert forbidden not in m["text"] and forbidden not in json.dumps(m["metadata"])


def test_insights_use_memory_then_fall_back_to_history(env, fake_memory):
    c, _ = env
    h = login(c, ALICE)
    assert c.get("/api/me/insights", headers=h).json()["welcome"].startswith("Welcome.")
    stream(c, h, BRIEF + " Writ petition under Article 226.")
    deadline = time.time() + 5
    while not fake_memory.added and time.time() < deadline:
        time.sleep(0.05)
    memory._insight_cache.clear()
    got = c.get("/api/me/insights", headers=h).json()
    assert got["source"] == "mem0" and got["welcome"] == "Welcome back. You recently verified 3 citations for a writ petition."

    class Broken:
        def get_all(self, **kw):
            raise RuntimeError("mem0 down")
    memory.set_client(Broken())
    fallback = c.get("/api/me/insights", headers=h).json()
    assert fallback["source"] == "history" and "3 citations" in fallback["welcome"]


def test_a_failing_memory_never_breaks_vetting_and_forget_works(env, fake_memory):
    c, _ = env

    class Broken:
        def add(self, *a, **k):
            raise RuntimeError("mem0 down")
    memory.set_client(Broken())
    ev, _ = stream(c, login(c, ALICE))
    assert ev[-1]["type"] == "completed"
    fake = type(fake_memory)()
    memory.set_client(fake)
    assert c.delete("/api/me/memory", headers=login(c, ALICE)).json() == {"status": "deleted"}
    assert fake.deleted == [{"user_id": ALICE}]


# ---------- contact and CORS ----------

def test_contact_saves_inquiry_and_is_rate_limited(env):
    c, state = env
    r = c.post("/api/contact", json={"name": " Asha ", "email": "asha@example.test", "message": "Hello"})
    assert r.status_code == 201 and r.json() == {"status": "received"}
    rows = db.list_inquiries(state["db_path"])
    assert len(rows) == 1 and rows[0]["name"] == "Asha"
    codes = [c.post("/api/contact", json={"name": "A", "email": "a@b.co", "message": "m"}).status_code for _ in range(10)]
    assert codes[-1] == 429


@pytest.mark.parametrize("body", [
    {"name": "A", "email": "bad", "message": "m"}, {"name": " ", "email": "a@b.co", "message": "m"},
    {"name": "A", "email": "a@b.co", "message": "  "}, {"name": "A", "email": "a@b.co"},
    {"name": "A", "email": "a@b.co", "message": "m" * 5001}])
def test_contact_validation(env, body):
    c, state = env
    assert c.post("/api/contact", json=body).status_code == 422
    assert db.list_inquiries(state["db_path"]) == []


def test_cors_allows_local_production_and_vercel_previews_only(env):
    c, _ = env
    for origin in ("http://localhost:3000", "https://citesafe-omega.vercel.app",
                   "https://citesafe-git-feature-x-team.vercel.app"):
        assert c.get("/api/health", headers={"Origin": origin}).headers["access-control-allow-origin"] == origin
    for origin in ("https://evil.example", "https://vercel.app.evil.example", "http://x.vercel.app"):
        assert "access-control-allow-origin" not in c.get("/api/health", headers={"Origin": origin}).headers
    pre = c.options("/api/vet-stream", headers={"Origin": "https://citesafe-omega.vercel.app",
                                                "Access-Control-Request-Method": "POST",
                                                "Access-Control-Request-Headers": "authorization,content-type"})
    assert pre.status_code == 200 and "authorization" in pre.headers["access-control-allow-headers"].lower()


def test_claims_shown_to_the_user_drop_the_trailing_case_name():
    from src.vetstream import clean_claim
    assert clean_claim("Police must register an FIR. Lalita Kumari v. Govt. of U.P.,.", "Lalita Kumari v. Govt. of U.P.") == \
        "Police must register an FIR."
    assert clean_claim("A plain claim.", "X v. Y") == "A plain claim."
    assert clean_claim("", "X v. Y") == ""


def test_domain_heuristic_does_not_confuse_arbitrary_with_arbitration():
    assert memory.infer_domain("Article 21 is satisfied by any procedure, however arbitrary.") == "a constitutional matter"
    assert memory.infer_domain("The arbitration clause under Section 11 of the Act.") == "an arbitration matter"
    assert memory.infer_domain("A writ petition under Article 226.") == "a writ petition"
    assert memory.infer_domain("Nothing recognisable here.") is None


# ---------- authority hierarchy ----------

def compilation_pdf():
    from tests.compilation_fixture import build_compilation_pdf
    return build_compilation_pdf()


BRIEF_FOR_COMPILATION = (b"IN THE HIGH COURT OF DELHI\nWRIT PETITION (C) 1 OF 2024\nPRAYER\nIt is prayed that the petition be allowed. "
                         b"As held in K.S. Puttaswamy, privacy is a fundamental right. Under Section 37 the review is narrow, "
                         b"see National Highways Authority of India v. PNC-BEL (JV).")


def compilation_search(q):
    """Finds every case of the generated compilation by its first party (so vendor-citation rows resolve too)."""
    from tests.compilation_fixture import ROWS
    out = []
    low = q.lower()
    for n, title, cite, date, prop in ROWS:
        first = title.split(" v. ")[0].lower().split()[0]
        if first in low:
            out.append({"href": f"https://indiankanoon.org/doc/{100 + n}/", "title": f"{title} on {date}", "body": prop})
    return out


def test_a_compilation_charges_primary_rows_only_and_exposes_the_exact_schema(env, monkeypatch):
    monkeypatch.setenv("CITESAFE_TRIAL_UNITS", "5")
    c, state = env
    state["search_fn"] = compilation_search
    h = login(c, ALICE)
    r = c.post("/api/vet-stream", files={"file": ("compilation.pdf", compilation_pdf(), "application/pdf"),
                                          "brief": ("petition.txt", BRIEF_FOR_COMPILATION, "text/plain")}, headers=h)
    ev, _ = sse(r)
    started = ev[0]
    assert started["type"] == "run_started" and started["total"] == 12 and started["hierarchy"] == "toa"
    assert started["units_charged"] == 2                       # ceil(12 / 8): the 2 embedded citations are free
    auth_event = next(e for e in ev if e["type"] == "authorities")
    assert auth_event["data"]["total_primary_authorities"] == 12 and auth_event["data"]["total_secondary_citations"] == 2
    assert ev[-1]["type"] == "completed" and ev[-1]["total"] == 12
    resolved = [e["data"] for e in ev if e["type"] == "citation_resolved"]
    assert len(resolved) == 12 and sorted(v["serial_no"] for v in resolved) == list(range(1, 13))

    run_id = started["run_id"]
    schema = c.get(f"/api/history/{run_id}/authorities", headers=h).json()
    assert set(schema) == {"total_primary_authorities", "total_secondary_citations", "authorities"}
    primary = schema["authorities"][11]
    assert set(primary) == {"entry_type", "serial_no", "case_name", "citation", "court_forum", "decision_date",
                            "page_found", "claimed_proposition_summary", "secondary_citations_embedded"}
    sec = primary["secondary_citations_embedded"][0]
    assert set(sec) == {"entry_type", "cited_as", "citation", "found_in_primary_case", "page_number", "quoted_context",
                        "role", "status_flag"} and sec["status_flag"] == "INTERNAL_REFERENCE_OK"
    assert c.get(f"/api/history/{run_id}/authorities", headers=login(c, BOB)).status_code == 404
    assert c.get("/api/history/nope/authorities", headers=h).status_code == 404
    assert c.get(f"/api/history/{run_id}/authorities").status_code == 401
    assert c.get(f"/api/history/{run_id}", headers=h).json()["hierarchy"] == "toa"


def test_secondary_citations_are_never_scored_called_fabricated_or_remembered(env, fake_memory):
    c, state = env
    state["search_fn"] = compilation_search
    h = login(c, ADMIN)
    ev, _ = sse(c.post("/api/vet-stream", files={"file": ("c.pdf", compilation_pdf(), "application/pdf"),
                                                  "brief": ("p.txt", BRIEF_FOR_COMPILATION, "text/plain")}, headers=h))
    names = {e["data"]["citation"] for e in ev if e["type"] == "citation_resolved"}
    assert "MANU/SC/0540/2010" not in " ".join(names) and len(names) == 12
    deadline = time.time() + 5
    while not fake_memory.added and time.time() < deadline:
        time.sleep(0.05)
    assert fake_memory.added and fake_memory.added[0]["metadata"]["citations"] == 12


def test_plain_text_briefs_are_flat_and_say_so(env):
    c, _ = env
    ev, _ = stream(c, login(c, ALICE))
    assert ev[0]["hierarchy"] == "flat" and ev[0]["notes"] == []   # no banner-worthy diagnostics


def test_vendor_citation_not_indexed_is_a_qualifier_not_a_fourth_verdict(env):
    c, state = env
    nhai = {"href": "https://indiankanoon.org/doc/9/", "title": "National Highways Authority Of India vs PNC-BEL (JV) on 26 July, 2019",
            "body": "x"}
    state["search_fn"] = lambda q: [nhai] if "PNC" in q else []
    state["doc_fn"] = lambda url: "Title\nEquivalent citations: AIR 2019 Del 1\n" + "judgment text " * 300
    brief = "Scope of review under Section 37. National Highways Authority of India v. PNC-BEL (JV), 2019 SCC OnLine Del 9461."
    ev, _ = stream(c, login(c, ALICE), brief)
    v = next(e["data"] for e in ev if e["type"] == "citation_resolved")
    assert v["verdict"] in ("VERIFIED_GOOD_LAW", "MISQUOTED_JUDGMENT")
    assert v["citation_confirmed"] is None and v["vendor_citation"] is True and v["match_basis"] == "PARTY_NAMES"
    assert v["match_note"].endswith("via party search (vendor citation not indexed)")


def test_a_standard_citation_missing_from_the_matched_judgment_gets_a_warning_not_a_fabricated_verdict(env):
    c, state = env
    anil = {"href": "https://indiankanoon.org/doc/7/", "title": "Anil Verma vs State Of Haryana on 28 February, 2019", "body": "x"}
    state["search_fn"] = lambda q: [anil] if "Anil" in q else []
    state["doc_fn"] = lambda url: "Anil Verma vs State of Haryana\nEquivalent citations: (2019) 7 SCC 1, 2019 CriLJ 55\n" + "bail order " * 400
    ev, _ = stream(c, login(c, ALICE), "Costs may be awarded. Anil Verma v. State of Haryana, (2019) 22 SCC 455.")
    v = next(e["data"] for e in ev if e["type"] == "citation_resolved")
    assert v["verdict"] != "FABRICATED_PRECEDENT" and v["citation_confirmed"] is False
    assert v["match_note"] == "Citation string not found in this judgment: check the reporter reference"


def test_pdf_uses_the_briefs_serial_numbers_and_lists_embedded_citations(env, tmp_path):
    c, state = env
    state["search_fn"] = compilation_search
    h = login(c, ADMIN)
    ev, _ = sse(c.post("/api/vet-stream", files={"file": ("c.pdf", compilation_pdf(), "application/pdf"),
                                                  "brief": ("p.txt", BRIEF_FOR_COMPILATION, "text/plain")}, headers=h))
    run_id = ev[0]["run_id"]
    pdf = c.get(f"/api/runs/{run_id}/pdf", headers=h).content
    text = " ".join("\n".join(p.extract_text() for p in PdfReader(io.BytesIO(pdf)).pages).split())
    assert "Authorities cited within this judgment (2)" in text and "recorded, not independently verified" in text
    assert "MANU/SC/0540/2010" in text and "Cited with approval" in text and "Distinguished" in text
    assert "National Highways Authority of India v. PNC-BEL (JV)" in text and "Sr. No. 12" in text


# ---------- document categories, human in the loop, existence-only ----------

class NoLLM:
    """A model client that fails the test if anything calls it."""
    def __init__(self):
        self.models = self
        self.calls = 0

    def generate_content(self, **kw):
        self.calls += 1
        raise AssertionError("existence-only checks must not call the model")


def upload(c, h, **extra):
    files = {"file": ("compilation.pdf", compilation_pdf(), "application/pdf")}
    files.update({k: v for k, v in extra.items() if isinstance(v, tuple)})
    data = {k: v for k, v in extra.items() if not isinstance(v, tuple)}
    return c.post("/api/vet-stream", files=files, data=data, headers=h)


def test_a_standalone_compilation_pauses_for_the_brief_and_costs_nothing(env):
    c, _ = env
    h = login(c, ALICE)
    ev, _ = sse(upload(c, h))
    assert len(ev) == 1 and ev[0]["type"] == "needs_brief_context"
    e = ev[0]
    assert e["message"].startswith("This document appears to be a Standalone Judgment Compilation / List of Authorities.")
    assert "proceed with citation existence checks only" in e["message"]
    da = e["document_analysis"]
    assert da["document_type"] == "CATEGORY_B_COMPILATION" and da["hitl_status"] == "PAUSED_NEEDS_BRIEF"
    assert da["primary_subject_area"] and da["total_authorities_detected"] == 14
    assert {a["preliminary_verdict"] for a in e["authorities"] if a["appearance_type"] == "PRIMARY_AUTHORITY"} == {
        "PROPOSITION_UNVERIFIABLE_WITHOUT_BRIEF"}
    assert c.get("/api/me", headers=h).json()["units_left"] == 1          # nothing was charged
    assert c.get("/api/history", headers=h).json()["runs"] == []          # and no run was saved
    r = c.post("/api/vet", files={"file": ("c.pdf", compilation_pdf(), "application/pdf")}, headers=h)
    assert r.status_code == 409 and r.json()["detail"]["code"] == "needs_brief_context"


def test_existence_only_never_calls_the_model_and_never_says_misquoted(env, monkeypatch):
    monkeypatch.setenv("CITESAFE_TRIAL_UNITS", "5")
    c, state = env
    state["client"] = NoLLM()
    state["search_fn"] = compilation_search
    state["doc_fn"] = lambda url: "Case\nEquivalent citations: AIR 2000 SC 1\n" + "text " * 600
    h = login(c, ALICE)
    ev, _ = sse(upload(c, h, mode="existence_only"))
    assert ev[0]["type"] == "run_started" and ev[0]["mode"] == "existence_only" and ev[0]["total"] == 12
    resolved = [e["data"] for e in ev if e["type"] == "citation_resolved"]
    assert len(resolved) == 12 and {v["verdict"] for v in resolved} == {"EXISTENCE_CONFIRMED"}
    done = ev[-1]
    assert done["type"] == "completed" and done["mode"] == "existence_only" and done["score"] is None
    assert done["confirmed"] == 12 and done["misquoted"] == 0 and done["fabricated"] == 0
    assert state["client"].calls == 0
    run = c.get(f"/api/history/{ev[0]['run_id']}", headers=h).json()
    assert run["mode"] == "existence_only" and run["score"] is None and run["summary"]["confirmed"] == 12
    pdf = c.get(f"/api/runs/{ev[0]['run_id']}/pdf", headers=h).content
    text = " ".join("\n".join(p.extract_text() for p in PdfReader(io.BytesIO(pdf)).pages).split())
    assert "Citation Existence Report" in text and "12 of 12" in text and "did NOT evaluate" in text


def test_existence_only_reports_could_not_confirm_instead_of_fabricated(env):
    c, state = env
    state["client"] = NoLLM()
    state["search_fn"] = lambda q: []
    ev, _ = sse(c.post("/api/vet-stream", headers=login(c, ADMIN), json={
        "text": "Delay is condonable. Dhanraj Bearings Ltd. v. Mohan Lal Kapoor, 2022:DHC:91234.", "mode": "existence_only"}))
    assert [e for e in ev if e["type"] == "citation_unresolved"][0]["reason"] == "Could not confirm: check this citation"
    assert not [e for e in ev if e["type"] == "citation_resolved"] and ev[-1]["confirmed"] == 0


def test_existence_recheck_stays_model_free(env):
    c, state = env
    state["client"] = NoLLM()
    flaky = {"on": True}
    state["search_fn"] = lambda q: [] if flaky["on"] else compilation_search(q)
    h = login(c, ADMIN)
    ev, _ = sse(c.post("/api/vet-stream", headers=h, json={
        "text": "Privacy is fundamental. K.S. Puttaswamy v. Union of India, (2017) 10 SCC 1.", "mode": "existence_only"}))
    u = next(e for e in ev if e["type"] == "citation_unresolved")
    flaky["on"] = False
    r = c.post("/api/vet-citation", headers=h, json={"case_name": u["case_name"], "reporter": u["reporter"], "claim": "",
                                                      "run_id": ev[0]["run_id"], "citation_id": u["id"]}).json()
    assert r["status"] == "resolved" and r["data"]["verdict"] == "EXISTENCE_CONFIRMED" and r["summary"]["confirmed"] == 1
    assert state["client"].calls == 0


def test_a_mode_must_be_known(env):
    c, _ = env
    assert c.post("/api/vet-stream", json={"text": BRIEF, "mode": "nonsense"}, headers=login(c, ALICE)).status_code == 422


def test_analysis_endpoint_lists_primary_and_embedded_authorities(env):
    c, state = env
    state["search_fn"] = compilation_search
    h = login(c, ADMIN)
    ev, _ = sse(upload(c, h, brief=("p.txt", BRIEF_FOR_COMPILATION, "text/plain")))
    a = c.get(f"/api/history/{ev[0]['run_id']}/analysis", headers=h).json()
    assert set(a) == {"document_analysis", "authorities"}
    da = a["document_analysis"]
    assert set(da) == {"document_type", "hitl_status", "primary_subject_area", "total_authorities_detected"}
    assert da["document_type"] == "CATEGORY_B_COMPILATION" and da["hitl_status"] == "NONE" and da["total_authorities_detected"] == 14
    first = a["authorities"][0]
    assert {"serial_no", "case_name", "raw_text_in_draft", "found_on_pages", "appearance_type", "embedded_under_case",
            "statutory_acronyms_resolved", "reporter_info", "search_queries", "preliminary_verdict"} <= set(first)
    assert set(first["search_queries"]) == {"tier_1_citation", "tier_2_expanded_party", "tier_3_contextual"}
    assert first["reporter_info"] == {"citation": "2023 SCC OnLine Del 5658", "reporter_type": "PROPRIETARY",
                                      "skip_tier_1_lookup": True}
    assert first["preliminary_verdict"] == "GENUINE_PRECEDENT"
    embedded = [x for x in a["authorities"] if x["appearance_type"] == "EMBEDDED_SECONDARY_REFERENCE"]
    assert len(embedded) == 2 and all(x["embedded_under_case"].startswith("National Highways") for x in embedded)
    assert all(x["preliminary_verdict"] is None for x in embedded)


def test_a_brief_supplies_the_propositions_and_extra_authorities(env, monkeypatch):
    monkeypatch.setenv("CITESAFE_TRIAL_UNITS", "5")
    c, state = env
    state["search_fn"] = compilation_search
    brief = (b"IN THE HIGH COURT OF DELHI\nPRAYER\nThe petitioner relies on K.S. Puttaswamy for the proposition that "
             b"privacy yields only to a proportionate law. It also cites Rajiv Suri v. DDA, (2021) 9 SCC 1.")
    h = login(c, ADMIN)
    ev, _ = sse(upload(c, h, brief=("p.txt", brief, "text/plain")))
    assert ev[0]["total"] == 13                                 # 12 grid rows + 1 authority cited only in the brief
    run = c.get(f"/api/history/{ev[0]['run_id']}", headers=h).json()
    puttaswamy = next(v for v in run["verdicts"] if v["serial_no"] == 2)
    assert "proportionate law" in puttaswamy["claim"]            # the proposition came from the brief, not the grid


def test_a_header_that_simply_omits_the_reporter_proves_nothing(env):
    """IndianKanoon headers omit many SCC citations: absence must not raise a false alarm (e.g. Sumitomo)."""
    c, state = env
    hit = {"href": "https://indiankanoon.org/doc/8/", "title": "Sumitomo Heavy Industries Ltd vs Oil & Natural Gas Company on 28 July, 2010", "body": "x"}
    state["search_fn"] = lambda q: [hit] if "Sumitomo" in q else []
    state["doc_fn"] = lambda url: "Equivalent citations: AIR 2010 SUPREME COURT 3400, (2010) 7 SCALE 279\n" + "award text " * 400
    ev, _ = stream(c, login(c, ALICE), "Scrutiny is narrow. Sumitomo Heavy Industries Limited v. ONGC, (2010) 11 SCC 296.")
    v = next(e["data"] for e in ev if e["type"] == "citation_resolved")
    assert v["citation_confirmed"] is None and v["match_note"] is None


def test_cors_allows_vercel_preview_origins_and_refuses_others(env):
    client, _ = env
    ok = client.options("/api/health", headers={"Origin": "https://citesafe-git-main-pranjalsoni12-4666.vercel.app",
                                                  "Access-Control-Request-Method": "GET"})
    assert ok.headers.get("access-control-allow-origin") == "https://citesafe-git-main-pranjalsoni12-4666.vercel.app"
    bad = client.options("/api/health", headers={"Origin": "https://evil.example",
                                                   "Access-Control-Request-Method": "GET"})
    assert "access-control-allow-origin" not in bad.headers


def test_typo_twins_of_one_authority_are_one_entity_and_one_credit(env):
    """Run 2eebc701: 8 raw hits for 6 authorities was charged, counted and reported as 8."""
    c, _ = env
    h = login(c, ALICE)
    twins = " ".join(f"Again, Case{i} Ltd. v. Other{i}, (2020) {i} SCC {i + 100}, says so." for i in range(1, 9))
    ev, _ = stream(c, h, brief_of(8) + " " + twins)
    started = ev[0]
    assert started["type"] == "run_started" and started["total"] == 8 and started["raw_mentions"] == 16
    assert started["units_charged"] == 1                                  # 16 raw strings, 8 entities: ceil(8 / 8)
    done = ev[-1]
    assert done["type"] == "completed" and done["total"] == 8
    resolved = [e for e in ev if e["type"] == "citation_resolved"]
    assert len(resolved) + len([e for e in ev if e["type"] == "citation_unresolved"]) == 8   # one card per entity, never a failed twin


def test_vet_returns_grounded_items_alongside_the_verdicts(env, monkeypatch):
    monkeypatch.setenv("CITESAFE_TRIAL_UNITS", "3")
    c, _ = env
    h = login(c, ALICE)
    body = c.post("/api/vet", json={"text": BRIEF}, headers=h).json()
    assert len(body["items"]) == len(body["verdicts"]) and body["items"]
    for item in body["items"]:
        assert item["primary_verdict"] in ("Verified Good Law", "Semi-Verified Record", "Misquoted Judgment", "Fabricated Precedent")
        assert item["quotation_accuracy"] in ("Verbatim", "Paraphrased", "Altered", "Distorted", "Fabricated Quote", "Reference Only")
        assert set(item) >= {"citation_no", "raw_citation", "case_name", "is_direct_quote", "source_anchor", "diff_html",
                             "judgment_holding_snippet", "finding_summary"}
        if item["primary_verdict"] == "Fabricated Precedent":
            assert item["diff_html"] is None and item["source_anchor"] is None and item["quotation_accuracy"] == "Fabricated Quote"


# ---------- the original brief stays available ----------

def test_the_submitted_brief_is_returned_numbered_after_the_run_and_stays_private(env):
    c, state = env
    h = login(c, ALICE)
    ev, _ = stream(c, login(c, ADMIN), BRIEF)
    run_id = ev[0]["run_id"]
    admin = login(c, ADMIN)
    r = c.get(f"/api/history/{run_id}/source", headers=admin)
    assert r.status_code == 200
    body = r.json()
    assert body["kind"] == "document" and body["legacy"] is False and body["text"] == BRIEF
    assert body["pages"][0]["page"] is None and body["pages"][0]["paragraphs"][0]["lines"][0].startswith("The police may refuse")
    assert c.get(f"/api/history/{run_id}/source", headers=h).status_code == 404
    assert c.get("/api/history/nope/source", headers=admin).status_code == 404


def test_a_brief_uploaded_with_a_compilation_is_what_is_stored(env):
    c, state = env
    admin = login(c, ADMIN)
    brief = "Counsel submits that the FIR is mandatory.\n\nSecond para.\fPage two text."
    ev, _ = sse(c.post("/api/vet-stream", json={"text": BRIEF, "brief_text": brief}, headers=admin))
    run_id = next(e["run_id"] for e in ev if e.get("run_id"))
    got = c.get(f"/api/history/{run_id}/source", headers=admin).json()
    assert got["kind"] == "brief" and [p["page"] for p in got["pages"]] == [1, 2] and "Counsel submits" in got["text"] and "Lalita" not in got["text"]


def test_case_assist_reaches_the_browser_and_the_stored_run_before_completed(env, monkeypatch):
    c, state = env
    monkeypatch.setattr(vetstream, "assist_qualifies", lambda v, d: v["verdict"] != "FABRICATED_PRECEDENT")

    def stub(v, d):
        v["case_assist"], v["case_assist_status"] = [{"id": "k1", "type": "SCENARIO_B_REPLACEMENT"}], "found"
        return v
    monkeypatch.setattr(vetstream, "case_assist_for", stub)
    admin = login(c, ADMIN)
    ev, _ = stream(c, admin)
    kinds = [e["type"] for e in ev]
    assist = [e for e in ev if e["type"] == "case_assist"]
    assert assist and all(e["status"] == "found" and e["cards"][0]["id"] == "k1" for e in assist)
    assert max(i for i, k in enumerate(kinds) if k == "case_assist") < kinds.index("completed")
    stored = c.get(f"/api/history/{ev[0]['run_id']}", headers=admin).json()
    assert all(v["case_assist_status"] == "found" for v in stored["verdicts"] if v["verdict"] != "FABRICATED_PRECEDENT")
