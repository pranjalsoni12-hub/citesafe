"""The persistent proposition cache (2026-10-21): the same judgment cited for the same proposition, by another user or after a restart,
costs no IndianKanoon call and no model call for 30 days. Exact wording only (after normalising case, punctuation and spaces): a verdict is
never served for different words. No client wording is stored in plaintext, and nothing from another brief reaches the card."""
import asyncio
import json
import sqlite3

import pytest

from src import db, propcache, vetcache, vetstream
from src.graph import Deps, vet_citation
from src.types import RawCitation
from tests.test_api import MANEKA, Client

REP = "(1978) 1 SCC 248"
NAME = "Maneka Gandhi v. Union of India"
CLAIM = "Liberty includes travel abroad."
JUDGMENT = ("Article 21 protects personal liberty. " * 40) + "The right to go abroad is part of personal liberty and liberty includes travel abroad. " * 3


class Counting:
    """Every outside call the pipeline makes: IndianKanoon search, IndianKanoon document fetch, the model."""

    def __init__(self):
        self.search, self.docs, self.llm = [], [], []
        self.client = Client()
        real = self.client.generate_content

        def generate_content(**kw):
            self.llm.append(kw["contents"][:40])
            return real(**kw)
        self.client.generate_content = generate_content

    def deps(self, path):
        def search(q):
            self.search.append(q)
            return [MANEKA] if "Maneka" in q or "1978" in q else []

        def doc(url):
            self.docs.append(url)
            return JUDGMENT
        return Deps(search_fn=search, client=self.client, db_path=path, doc_fn=doc, web_search_fn=lambda q: [])

    def total(self):
        return len(self.search) + len(self.docs) + len(self.llm)


def cite(claim=CLAIM, name=NAME, cid="c1"):
    return RawCitation(id=cid, raw_text=f"{name}, {REP}", case_name=name, reporter=REP, year=1978, court="Supreme Court of India",
                       claimed_holding=claim, serial_no=1)


@pytest.fixture
def path(tmp_path, monkeypatch):
    monkeypatch.setenv("CITESAFE_PROPOSITION_CACHE", "1")
    p = tmp_path / "c.db"
    db.init_db(p)
    return p


def restart(path):
    """A Railway restart: the in-memory verdict cache is gone, and so is the judgment-text cache, to prove the verdict alone answers."""
    vetcache.clear()
    with sqlite3.connect(path) as conn:
        conn.execute("DELETE FROM precedent_cache")
        conn.execute("DELETE FROM citation_aliases")


def test_a_repeated_proposition_makes_no_indiankanoon_or_model_call(path):
    first = Counting()
    kind, v1, _ = vet_citation(cite(), first.deps(path))
    assert kind == "verdict" and v1["status"] == "VERIFIED_GOOD_LAW" and first.llm and first.search
    restart(path)
    second = Counting()
    kind, v2, _ = vet_citation(cite(cid="c9"), second.deps(path))
    assert second.total() == 0, (second.search, second.docs, second.llm)
    assert kind == "verdict" and v2["status"] == v1["status"] and v2["source"] == "CACHE" and v2["citation_id"] == "c9"
    assert v2["canonical_url"] == v1["canonical_url"]


def test_only_the_same_words_are_served(path):
    vet_citation(cite(), Counting().deps(path))
    restart(path)
    same = Counting()
    vet_citation(cite("LIBERTY includes   travel abroad"), same.deps(path))
    assert same.llm == []                                   # case, punctuation and spacing do not matter
    restart(path)
    other = Counting()
    _, v, _ = vet_citation(cite("Liberty does not include travel abroad."), other.deps(path))
    assert other.llm and v["source"] != "CACHE"             # one word that changes the law is a different proposition


def test_an_entry_older_than_thirty_days_is_refreshed(path):
    vet_citation(cite(), Counting().deps(path))
    with sqlite3.connect(path) as conn:
        conn.execute("UPDATE proposition_cache SET updated_at = datetime('now', '-31 days')")
    restart(path)
    again = Counting()
    _, v, _ = vet_citation(cite(), again.deps(path))
    assert again.llm and v["source"] != "CACHE"
    with sqlite3.connect(path) as conn:
        age = conn.execute("SELECT julianday('now') - julianday(updated_at) FROM proposition_cache WHERE kind = 'verdict'").fetchone()[0]
    assert age < 1                                          # the fresh verdict replaced the stale one


def test_a_different_party_on_the_same_citation_never_inherits_the_verdict(path):
    vet_citation(cite(), Counting().deps(path))
    restart(path)
    fake = Counting()
    _, v, _ = vet_citation(cite(name="Quasar Traders v. Union of India"), fake.deps(path))
    assert fake.search and (not isinstance(v, dict) or v.get("source") != "CACHE")


def test_results_that_depend_on_search_availability_are_never_stored(path):
    nothing = Counting()
    deps = nothing.deps(path)
    deps.search_fn = lambda q: []
    vet_citation(cite(name="Quasar Traders v. Union of India"), deps)
    assert propcache.put_verdict(cite(), {"status": "FABRICATED_PRECEDENT"}, "m", path) is False
    assert propcache.put_verdict(cite(), {"status": "VERIFIED_GOOD_LAW", "citation_confirmed": False}, "m", path) is False
    with sqlite3.connect(path) as conn:
        assert conn.execute("SELECT COUNT(*) FROM proposition_cache").fetchone()[0] == 0


def test_no_client_wording_is_stored_and_no_other_brief_reaches_the_card(path):
    claim = "Liberty includes travel abroad, as Counsel for Acme Widgets Pvt Ltd submits."
    first = cite(claim)
    _, v1, _ = vet_citation(first, Counting().deps(path))
    propcache.put_verdict(first, {**v1, "source": "LIVE_SCRAPE", "discrepancy": {"kind": "internal", "valid": REP, "typos": ["x"]},
                                  "sources": [{"url": "u"}]}, propcache.model_id(Client()), path, tested=True)
    with sqlite3.connect(path) as conn:
        rows = [" ".join(str(x) for x in r) for r in conn.execute("SELECT * FROM proposition_cache")]
    assert rows and not any("Acme" in r or "travel" in r for r in rows)
    restart(path)
    _, v2, _ = vet_citation(cite(claim, cid="c7"), Counting().deps(path))
    assert v2["source"] == "CACHE" and "discrepancy" not in v2 and "sources" not in v2 and v2["citation_id"] == "c7"


def test_a_human_reverify_bypasses_and_replaces_the_entry(path):
    vet_citation(cite(), Counting().deps(path))
    restart(path)
    again = Counting()
    _, v, _ = vet_citation(cite(), again.deps(path), fresh=True)
    assert again.llm and v["source"] != "CACHE"


# ---------- later treatment ----------

def _audit_run(path, monkeypatch, audit_fn):
    monkeypatch.setattr(vetstream, "assist_qualifies", lambda v, deps: False)
    monkeypatch.setattr(vetstream, "audit_qualifies", lambda v, deps: True)
    monkeypatch.setattr(vetstream, "authority_audit_for", audit_fn)
    wire = []

    async def emit(e):
        wire.append(json.loads(json.dumps(e)))
    asyncio.run(vetstream.vet_all([cite()], Counting().deps(path), emit))
    return [e for e in wire if e["type"] == "authority_audit"]


BLOCK = {"treatment_status": "NO_ADVERSE_TREATMENT_FOUND", "checked_count": 5, "checked_on": "2026-10-05",
         "coverage": "Checked: Static Legislative Registry · 5 later judgments on IndianKanoon · 2026-10-05"}


def test_a_repeated_proposition_reuses_its_later_treatment_check(path, monkeypatch):
    calls = []

    def audit(v, deps):
        calls.append(v["claim"])
        return dict(BLOCK)
    first = _audit_run(path, monkeypatch, audit)
    restart(path)
    second = _audit_run(path, monkeypatch, audit)
    assert len(calls) == 1
    assert first[0]["status"] == second[0]["status"] == "done" and second[0]["block"] == first[0]["block"]
    assert second[0]["block"]["checked_on"] == "2026-10-05"     # a cached check says when it was really made


def test_a_registry_change_redoes_the_later_treatment_check(path, monkeypatch):
    calls = []
    audit = lambda v, deps: (calls.append(1), dict(BLOCK))[1]  # noqa: E731
    _audit_run(path, monkeypatch, audit)
    monkeypatch.setattr(propcache, "registry_version", lambda: "a-new-amending-act")
    restart(path)
    _audit_run(path, monkeypatch, audit)
    assert len(calls) == 2


def test_a_check_that_could_not_be_done_is_never_remembered(path, monkeypatch):
    calls = []
    _audit_run(path, monkeypatch, lambda v, deps: calls.append(1))      # unavailable: no block
    restart(path)
    got = _audit_run(path, monkeypatch, lambda v, deps: (calls.append(1), dict(BLOCK))[1])
    assert len(calls) == 2 and got[0]["status"] == "done"


def test_a_new_further_proposition_is_judged_even_when_the_lead_verdict_came_from_the_cache(path, monkeypatch):
    monkeypatch.setattr(vetstream, "assist_qualifies", lambda v, deps: False)
    monkeypatch.setattr(vetstream, "audit_qualifies", lambda v, deps: False)

    def run(props):
        counting, wire = Counting(), []

        async def emit(e):
            wire.append(e)
        verdicts, _ = asyncio.run(vetstream.vet_all([cite()], counting.deps(path), emit, propositions={"c1": props}))
        return verdicts[0], counting
    run([])
    restart(path)
    extra = {"claim": "The procedure established by law must be fair, just and reasonable.", "locations": []}
    v, counting = run([extra])
    assert v["propositions"][0]["verdict"] == "VERIFIED_GOOD_LAW"       # judged, not 'Not compared'
    assert len(counting.llm) == 1 and len(counting.search) == 0 and len(counting.docs) == 1   # only the new point cost anything
    restart(path)
    v, counting = run([extra])
    assert v["propositions"][0]["verdict"] == "VERIFIED_GOOD_LAW" and counting.total() == 0
