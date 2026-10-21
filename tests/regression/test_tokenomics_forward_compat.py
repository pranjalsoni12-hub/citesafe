"""Forward compatibility for a paid model tier and a Postgres database (2026-10-21): limits come from the environment (0 / unset =
unlimited), a cached later-treatment check is served even when the daily cap is spent (the cache is read BEFORE the cap), the Streamlit
path uses the same proposition cache as the web pipeline, and the storage SQL carries no SQLite-only functions."""
import asyncio
import json
import pathlib
import re
import sqlite3
import time

import pytest

from src import db, llm, propcache, resilience, vetcache, vetstream
from src.graph import audit_brief
from src.resilience import APIUnavailable
from tests.regression.test_proposition_cache import BLOCK, CLAIM, Counting, cite, restart
from tests.test_llm_groq import client as groq_client


@pytest.fixture
def path(tmp_path, monkeypatch):
    monkeypatch.setenv("CITESAFE_PROPOSITION_CACHE", "1")
    p = tmp_path / "c.db"
    db.init_db(p)
    return p


# ---------- 1. limits from the environment ----------

def test_no_daily_token_limit_set_means_no_local_stop(monkeypatch):
    for value in (None, "", "0"):
        if value is None:
            monkeypatch.delenv("GROQ_DAILY_TOKEN_LIMIT", raising=False)
        else:
            monkeypatch.setenv("GROQ_DAILY_TOKEN_LIMIT", value)
        c, fake = groq_client('{"a": 1}')
        c.models.generate_content(model="m", contents="p" * 3200, config={})
        assert len(fake.calls) == 1 and not resilience.daily_limited()
        llm._DAY.reset()


def test_a_configured_daily_token_limit_stops_before_the_call_and_sets_the_cap(monkeypatch):
    monkeypatch.setenv("GROQ_DAILY_TOKEN_LIMIT", "2500")
    c, fake = groq_client('{"a": 1}', '{"a": 2}')
    c.models.generate_content(model="m", contents="p" * 3200, config={})      # ~1,900 tokens: fits
    with pytest.raises(APIUnavailable) as e:
        c.models.generate_content(model="m", contents="p" * 3200, config={})  # would pass 2,500: never sent
    assert e.value.daily_limit and len(fake.calls) == 1
    assert resilience.daily_limited("Groq") and resilience.daily_limit_until("Groq") > time.time()


def test_retry_call_never_retries_a_daily_limit(no_real_backoff_sleeps):
    calls = []

    def fn():
        calls.append(1)
        raise APIUnavailable("Groq", "daily token budget", 429, daily_limit=True)
    with pytest.raises(APIUnavailable) as e:
        resilience.retry_call(fn, "Groq")
    assert e.value.daily_limit and calls == [1] and no_real_backoff_sleeps == []


def test_a_zero_per_minute_limit_means_no_throttle(monkeypatch, no_real_backoff_sleeps):
    monkeypatch.setenv("GROQ_TPM", "0")
    w = llm._TokenWindow()
    for _ in range(10):
        w.reserve(50_000)
    assert no_real_backoff_sleeps == []


def test_an_unset_per_minute_limit_keeps_the_free_tier_default(monkeypatch):
    monkeypatch.delenv("GROQ_TPM", raising=False)
    assert llm._TokenWindow.limit() == 7000


# ---------- 2. the cache is read before the daily cap ----------

def _run(path, monkeypatch, audit_fn, props=None):
    monkeypatch.setattr(vetstream, "assist_qualifies", lambda v, deps: False)
    monkeypatch.setattr(vetstream, "audit_eligible", lambda v, deps: True)
    monkeypatch.setattr(vetstream, "authority_audit_for", audit_fn)
    wire = []

    async def emit(e):
        wire.append(json.loads(json.dumps(e)))
    verdicts, _ = asyncio.run(vetstream.vet_all([cite()], Counting().deps(path), emit, propositions={"c1": props or []}))
    return verdicts, [e for e in wire if e["type"] == "authority_audit"]


def _cap():
    resilience.set_daily_limit("Groq", time.time() + 3600)


def test_a_cached_later_treatment_check_is_served_while_the_daily_cap_holds(path, monkeypatch):
    calls = []
    audit = lambda v, deps: (calls.append(1), dict(BLOCK))[1]  # noqa: E731
    _run(path, monkeypatch, audit)
    restart(path)
    _cap()
    verdicts, events = _run(path, monkeypatch, audit)
    assert len(calls) == 1
    assert events[0]["status"] == "done" and events[0]["block"]["checked_on"] == "2026-10-05"
    assert verdicts[0]["authority_audit_status"] == "done"


def test_an_uncached_check_under_the_cap_is_not_checked_and_never_started(path, monkeypatch):
    calls = []
    _cap()
    verdicts, events = _run(path, monkeypatch, lambda v, deps: (calls.append(1), dict(BLOCK))[1])
    assert calls == []
    assert verdicts[0]["authority_audit_status"] == "unavailable" and events[0]["status"] == "unavailable"


def test_a_further_propositions_cached_check_is_served_under_the_cap(path, monkeypatch):
    extra = {"claim": "The procedure established by law must be fair, just and reasonable.", "locations": []}
    calls = []
    audit = lambda v, deps: (calls.append(v["claim"]), dict(BLOCK))[1]  # noqa: E731
    _run(path, monkeypatch, audit, [extra])
    restart(path)
    _cap()
    verdicts, events = _run(path, monkeypatch, audit, [extra])
    assert len(calls) == 2                                       # both checks ran once, in the first run only
    prop = [e for e in events if e.get("proposition") == 0]
    assert prop and prop[0]["status"] == "done" and verdicts[0]["propositions"][0]["verdict"] == "VERIFIED_GOOD_LAW"


# ---------- 3. the Streamlit path uses the same cache ----------

BRIEF = f"{CLAIM} Maneka Gandhi v. Union of India, (1978) 1 SCC 248."


def _streamlit(path, counting, **kw):
    d = counting.deps(path)
    return audit_brief(BRIEF, search_fn=d.search_fn, client=d.client, db_path=path, doc_fn=d.doc_fn, **kw)


def _judging(counting):
    return [x for x in counting.llm if not x.startswith("Extract every")]


def test_streamlit_reuses_the_web_pipelines_verdict_and_later_treatment(path):
    first = Counting()
    state = _streamlit(path, first)
    v = state["verified"][0]
    assert v["status"] == "VERIFIED_GOOD_LAW" and _judging(first)
    card = {"url": v["canonical_url"], "claim": vetstream.clean_claim(CLAIM, "Maneka Gandhi v. Union of India"), "verdict": v["status"]}
    assert propcache.put_audit(card, dict(BLOCK), propcache.model_id(first.client), path)
    restart(path)
    second = Counting()
    state = _streamlit(path, second)
    v = state["verified"][0]
    assert _judging(second) == [] and second.search == [] and second.docs == []
    assert v["source"] == "CACHE" and v["authority_audit"]["checked_on"] == "2026-10-05"


def test_the_eval_harness_measures_the_model_not_the_cache(path):
    _streamlit(path, Counting())
    restart(path)
    again = Counting()
    _streamlit(path, again, use_proposition_cache=False)
    assert _judging(again)


# ---------- 4. portable SQL ----------

def test_the_placeholder_seam_speaks_each_drivers_paramstyle(monkeypatch):
    q = "SELECT * FROM proposition_cache WHERE cache_key = ? AND updated_at >= ?"
    assert db.sql(q) == q
    monkeypatch.setattr(db, "PARAMSTYLE", "format")
    assert db.sql(q) == "SELECT * FROM proposition_cache WHERE cache_key = %s AND updated_at >= %s"


@pytest.mark.parametrize("name", ["src/db.py", "src/propcache.py"])
def test_no_sqlite_only_sql_remains(name):
    text = (pathlib.Path(__file__).resolve().parents[2] / name).read_text()
    for pattern in (r"julianday\(", r"datetime\(\s*'now", r"\browid\b", r"INSERT OR ", r"(?<!\.)strftime\("):
        assert not re.search(pattern, text, re.I), (name, pattern)


def test_the_ttl_still_expires_a_row_written_thirty_one_days_ago(path):
    from src.graph import vet_citation
    vet_citation(cite(), Counting().deps(path))
    with sqlite3.connect(path) as conn:
        conn.execute("UPDATE proposition_cache SET updated_at = ?", (db.utc_stamp(days_ago=31),))
    restart(path)
    again = Counting()
    _, v, _ = vet_citation(cite(), again.deps(path))
    assert again.llm and v["source"] != "CACHE"


def test_an_alias_older_than_its_ttl_still_expires(path):
    db.put_alias("(1978) 1 SCC 248", "UNVERIFIED", source_url="https://x.example/a", db_path=path)
    assert db.get_alias("(1978) 1 SCC 248", path) is not None
    with sqlite3.connect(path) as conn:
        conn.execute("UPDATE citation_aliases SET created_at = ?", (db.utc_stamp(days_ago=400),))
    assert db.get_alias("(1978) 1 SCC 248", path) is None
