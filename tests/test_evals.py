import json
import re
from collections import Counter

import pytest

from src import db, evals
from src.evals import compute_metrics, load_gold, run_benchmark
from src.extractor import extract_citations


# ---------- gold file ----------

def test_gold_file_structure():
    gold = load_gold()
    assert len(gold) == 50
    assert Counter(r["category"] for r in gold) == {
        "authentic": 20, "fabricated": 10, "overruled": 10, "mismatch": 10}
    # 3-verdict engine ignores later history: overruled-but-real judgments are expected to be Verified
    assert Counter(r["expected_status"] for r in gold) == {
        "VERIFIED_GOOD_LAW": 30, "FABRICATED_PRECEDENT": 10, "MISQUOTED_JUDGMENT": 10}
    assert {r["expected_status"] for r in gold if r["category"] == "overruled"} == {"VERIFIED_GOOD_LAW"}
    assert len({r["id"] for r in gold}) == 50
    for r in gold:
        for k in ("case_name", "reporter", "claimed_holding", "expected_status",
                  "expected_canonical_url"):
            assert k in r
        if r["expected_status"] == "FABRICATED_PRECEDENT":
            assert r["expected_canonical_url"] is None
        else:
            assert re.fullmatch(r"https://indiankanoon\.org/doc/\d+/", r["expected_canonical_url"])
            for u in r["alt_canonical_urls"]:
                assert re.fullmatch(r"https://indiankanoon\.org/doc/\d+/", u)


def test_gold_courts_cover_sc_and_delhi_hc():
    courts = {r["court"] for r in load_gold()}
    assert {"Supreme Court of India", "Delhi High Court"} <= courts


def test_every_gold_brief_extracts_to_exactly_one_matching_citation():
    for r in load_gold():
        cites = extract_citations(evals.brief_for(r))
        assert len(cites) == 1, r["id"]
        assert cites[0]["reporter"] == r["reporter"], r["id"]
        assert cites[0]["case_name"] == r["case_name"], r["id"]


def test_load_gold_validation(tmp_path):
    p = tmp_path / "g.json"
    p.write_text(json.dumps({"records": [{"id": "x"}]}))
    with pytest.raises(ValueError):
        load_gold(p)
    rec = {"id": "a", "case_name": "A v. B", "reporter": "r", "claimed_holding": "h",
           "expected_status": "NOPE", "expected_canonical_url": None}
    p.write_text(json.dumps([rec]))
    with pytest.raises(ValueError):
        load_gold(p)
    rec["expected_status"] = "VERIFIED_GOOD_LAW"
    p.write_text(json.dumps([rec, rec]))
    with pytest.raises(ValueError):
        load_gold(p)


# ---------- compute_metrics ----------

def row(exp, pred, *, url=None, got=None, alts=(), source="LIVE_SCRAPE", relaxed=False,
        quote=None, text=None, lat=100.0):
    return {"id": "r", "expected_status": exp, "predicted_status": pred, "expected_url": url,
            "alt_urls": list(alts), "canonical_url": got, "source": source, "relaxed": relaxed,
            "evidence_quote": quote, "retrieved_text": text, "latency_ms": lat}


U1, U2 = "https://indiankanoon.org/doc/1/", "https://indiankanoon.org/doc/2/"
V, F, M = ("VERIFIED_GOOD_LAW", "FABRICATED_PRECEDENT", "MISQUOTED_JUDGMENT")


def test_perfect_run():
    rows = [row(V, V, url=U1, got=U1), row(F, F, source="LIVE_SCRAPE"),
            row(V, V, url=U2, got=U2), row(M, M, url=U1, got=U1)]
    m = compute_metrics(rows)
    assert m["retrieval_recall_at_1"] == 1.0
    assert m["hallucination_precision"] == m["hallucination_recall"] == 1.0
    assert m["critical_false_negative_rate"] == 0.0
    assert m["ratio_misalignment_f1"] == 1.0
    assert m["accuracy"] == 1.0 and m["total_samples"] == 4


def test_fabricated_marked_good_is_critical_false_negative():
    rows = [row(F, V, source="LIVE_SCRAPE"), row(F, F), row(V, V, url=U1, got=U1)]
    m = compute_metrics(rows)
    assert m["critical_false_negative_rate"] == 0.5
    assert m["hallucination_recall"] == 0.5
    assert m["hallucination_precision"] == 1.0


def test_hallucination_precision_penalises_false_alarms():
    rows = [row(V, F, url=U1), row(F, F), row(M, F, url=U2), row(F, V)]
    m = compute_metrics(rows)
    assert m["hallucination_precision"] == pytest.approx(1 / 3)
    assert m["hallucination_recall"] == 0.5


def test_recall_at_1_ignores_null_urls_and_honours_alts():
    rows = [row(V, V, url=U1, got=U1), row(V, V, url=U1, got=U2, alts=[U2]),
            row(V, V, url=U1, got=None), row(F, F)]
    assert compute_metrics(rows)["retrieval_recall_at_1"] == pytest.approx(2 / 3)


def test_mismatch_f1():
    rows = [row(M, M), row(M, V), row(V, M), row(V, V)]
    m = compute_metrics(rows)  # tp=1 fp=1 fn=1 -> p=r=.5 -> f1=.5
    assert m["ratio_misalignment_f1"] == 0.5


def test_faithfulness_substring_and_whitespace():
    rows = [row(V, V, quote="Bail  is a\nright", text="Held that Bail is a right always."),
            row(V, V, quote="not in text", text="Held that Bail is a right always."),
            row(V, V, quote=None, text="text")]
    assert compute_metrics(rows)["faithfulness_score"] == 0.5


def test_relaxation_cache_and_latency():
    rows = [row(V, V, relaxed=True, lat=100), row(V, V, source="CACHE", lat=300),
            row(F, "EXTRACTION_FAILED", source=None, lat=200), row(V, V, lat=400)]
    m = compute_metrics(rows)
    assert m["query_relaxation_rate"] == 0.25
    assert m["cache_hit_ratio"] == pytest.approx(1 / 3)
    assert m["avg_latency_ms"] == 250.0
    assert m["confusion"][F]["EXTRACTION_FAILED"] == 1


def test_zero_denominators_are_safe():
    m = compute_metrics([])
    assert all(m[k] == 0.0 for k in (
        "retrieval_recall_at_1", "hallucination_precision", "hallucination_recall",
        "critical_false_negative_rate", "faithfulness_score", "ratio_misalignment_f1",
        "cache_hit_ratio", "avg_latency_ms", "query_relaxation_rate"))


# ---------- run_benchmark with fakes ----------

HIT = {"href": "https://indiankanoon.org/doc/111/", "title": "Ram Kumar vs State Of Bihar",
       "body": "Bail is a right."}
OLD = {"href": "https://indiankanoon.org/doc/222/", "title": "Old Mills Ltd vs Union Of India",
       "body": "Old rule was laid down."}


def fake_search(q):
    if "Ram Kumar" in q:
        return [HIT]
    if "Old Mills" in q:
        return [OLD]
    return []


from tests._fakes import accusing  # noqa: E402


class FakeClient:
    def __init__(self):
        self.models = self

    def generate_content(self, **kw):
        p = kw["contents"]
        if p.startswith("Extract every"):
            return type("R", (), {"text": "[]"})()
        j = {"holding_supported": "FALSEHOLD" not in p,
             "confidence": 0.95, "notes": "n", "supporting_quote": "Bail is a right."
             if "Ram Kumar" in p else ""}
        if "FALSEHOLD" in p:
            j = accusing(p, j)
        return type("R", (), {"text": json.dumps(j)})()


def gold_rec(i, name, rep, hold, status, url=None):
    return {"id": f"T{i}", "case_name": name, "reporter": rep, "claimed_holding": hold,
            "expected_status": status, "expected_canonical_url": url, "alt_canonical_urls": [],
            "category": "t"}


MINI = [
    gold_rec(1, "Ram Kumar v. State of Bihar", "(2010) 5 SCC 100", "bail is a right", V,
             "https://indiankanoon.org/doc/111/"),
    gold_rec(2, "Zorba Traders v. State of Assam", "(2019) 87 SCC 4501", "duty is refundable", F),
    gold_rec(3, "Old Mills Ltd. v. Union of India", "AIR 1967 SC 1643", "old rule", V,
             "https://indiankanoon.org/doc/222/"),
    gold_rec(4, "Ram Kumar v. State of Bihar", "(2010) 5 SCC 100", "FALSEHOLD applies to bail as a right", M,
             "https://indiankanoon.org/doc/111/"),
]


@pytest.fixture
def dbp(tmp_path):
    return tmp_path / "e.db"


def test_run_benchmark_end_to_end(dbp):
    seen = []
    out = run_benchmark(MINI, search_fn=fake_search, client=FakeClient(), db_path=dbp,
                        progress=lambda i, n, r: seen.append((i, n, r["id"])))
    assert seen == [(1, 4, "T1"), (2, 4, "T2"), (3, 4, "T3"), (4, 4, "T4")]
    preds = [r["predicted_status"] for r in out["rows"]]
    assert preds == [V, F, V, M]
    rep = out["report"]
    assert rep["total_samples"] == 4
    assert rep["retrieval_recall_at_1"] == 1.0
    assert rep["critical_false_negative_rate"] == 0.0
    assert rep["hallucination_precision"] == rep["hallucination_recall"] == 1.0
    assert rep["ratio_misalignment_f1"] == 1.0
    assert rep["faithfulness_score"] == 1.0
    assert rep["query_relaxation_rate"] == 0.75  # the fake index only knows names: found by the party-name attempt
    assert rep["cache_hit_ratio"] == 0.25  # T4 reuses T1's cached case
    assert rep["avg_latency_ms"] > 0


def test_run_benchmark_persists_and_lists_history(dbp):
    out = run_benchmark(MINI, search_fn=fake_search, client=FakeClient(), db_path=dbp)
    hist = db.list_eval_reports(dbp)
    assert len(hist) == 1 and hist[0]["run_id"] == out["report"]["run_id"]
    assert hist[0]["total_samples"] == 4
    out2 = run_benchmark(MINI[:1], search_fn=fake_search, client=FakeClient(), db_path=dbp)
    assert [h["run_id"] for h in db.list_eval_reports(dbp)][0] == out2["report"]["run_id"]


def test_run_benchmark_save_false(dbp):
    run_benchmark(MINI[:1], search_fn=fake_search, client=FakeClient(), db_path=dbp, save=False)
    assert db.list_eval_reports(dbp) == []


def test_extraction_failure_and_errors_are_recorded(dbp):
    unparseable = gold_rec(9, "Rao v. Gupta", "Civil Suit 45 of 2019", "rent is due", F)

    def boom(q):
        raise RuntimeError("network down")

    out = run_benchmark([unparseable, MINI[0]], search_fn=boom, client=FakeClient(), db_path=dbp)
    assert out["rows"][0]["predicted_status"] == "EXTRACTION_FAILED"
    assert out["rows"][1]["predicted_status"] == "UNRESOLVED"  # one citation's crash is isolated, not fatal
    assert out["metrics"]["confusion"][F]["EXTRACTION_FAILED"] == 1


def test_throttle_sleeps_between_records(dbp, monkeypatch):
    import types
    slept = []
    # patch only evals' own view of `time` (the real time.sleep is process-wide and other threads use it)
    monkeypatch.setattr(evals, "time", types.SimpleNamespace(sleep=slept.append, perf_counter=evals.time.perf_counter))
    run_benchmark(MINI[:3], search_fn=fake_search, client=FakeClient(), db_path=dbp, throttle_s=0.5)
    assert slept == [0.5, 0.5]


def test_category_accuracy_shows_the_overruled_blind_spot():
    rows = [dict(row(V, V, url=U1, got=U1), category="authentic"),
            dict(row(V, V, url=U2, got=U2), category="overruled"),
            dict(row(V, M), category="overruled"),
            dict(row(F, F), category="fabricated")]
    acc = compute_metrics(rows)["category_accuracy"]
    assert acc["overruled"] == {"n": 2, "correct": 1, "accuracy": 0.5}
    assert acc["authentic"]["accuracy"] == 1.0 and acc["fabricated"]["accuracy"] == 1.0


def test_unresolved_citations_are_recorded_as_misses_not_verdicts(dbp):
    from src.retriever import SearchUnavailable

    def down(q):
        raise SearchUnavailable("down")

    out = run_benchmark(MINI[:1], search_fn=down, client=FakeClient(), db_path=dbp)
    assert out["rows"][0]["predicted_status"] == "UNRESOLVED"
    assert out["metrics"]["confusion"][V]["UNRESOLVED"] == 1 and out["metrics"]["accuracy"] == 0.0
