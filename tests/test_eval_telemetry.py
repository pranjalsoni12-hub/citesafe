"""Golden-set telemetry in Langfuse (src/evals.py, src/tracing.py, src/retriever.py): per-record trace with rubric scores, categorical failure
modes, IndianKanoon request counts and cost; the JSON report is unchanged. Offline: an in-memory span exporter, a recorder in place of the
score API, fakes in place of IndianKanoon. No network."""
import json
import math
import sys
import urllib.error

import pytest

from src import evals, retriever, tracing
from src.evals import grade, load_golden
from tests.test_evals_golden import NA, NO_ADV, F, M, R, U, V, pred, record
from tests.test_tracing import by_name, everything, exporter, meta, spans  # noqa: F401  (exporter is a fixture)


@pytest.fixture
def scores(exporter, monkeypatch):
    """Tracing on (in-memory spans) and every score call recorded instead of sent."""
    sent = []
    lf = tracing._get()

    def record_score(**kw):
        sent.append({**kw, "_trace": lf.get_current_trace_id()})
    monkeypatch.setattr(lf, "score_current_trace", record_score)
    return sent


def by(sent, name):
    return [s for s in sent if s["name"] == name]


# ---------- the IndianKanoon meter (retriever._ik_request is the only HTTP door) ----------

class _Resp:
    def __init__(self, body):
        self.body = body

    def read(self):
        return self.body

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def test_the_meter_counts_search_and_doc_requests_and_their_outcome(monkeypatch):
    monkeypatch.setattr(retriever, "_pace", lambda: None)
    answers = iter([_Resp(b'{"docs": []}'), _Resp(b'{"doc": "x"}'),
                    urllib.error.HTTPError("u", 402, "Payment Required", {}, None), TimeoutError()])

    def urlopen(req, timeout=None, context=None):
        a = next(answers)
        if isinstance(a, BaseException):
            raise a
        return a
    monkeypatch.setattr(retriever.urllib.request, "urlopen", urlopen)
    before = retriever.ik_usage()
    retriever._ik_request("https://api.indiankanoon.org/search/?formInput=x", "tok", "GET")
    retriever._ik_request("https://api.indiankanoon.org/doc/1/", "tok", "GET")
    for url in ("https://api.indiankanoon.org/search/?formInput=y", "https://api.indiankanoon.org/doc/2/"):
        with pytest.raises(retriever._IKError):
            retriever._ik_request(url, "tok", "GET")
    d = retriever.ik_delta(before, retriever.ik_usage())
    assert d == {"ik_requests": 4, "ik_search": 2, "ik_doc": 2, "ik_failed": 2, "ik_cost_inr": 0.7}   # one search 0.50 + one doc 0.20


def test_only_served_requests_are_costed_and_prices_can_be_set(monkeypatch):
    before = {"search_ok": 1}
    after = {"search_ok": 4, "search_failed": 2, "doc_ok": 5, "doc_failed": 1}
    assert retriever.ik_delta(before, after) == {"ik_requests": 11, "ik_search": 5, "ik_doc": 6, "ik_failed": 3, "ik_cost_inr": 2.5}
    monkeypatch.setenv("IK_PRICE_SEARCH_INR", "1")
    monkeypatch.setenv("IK_PRICE_DOC_INR", "0.1")
    assert retriever.ik_delta({}, {"search_ok": 2, "doc_ok": 3})["ik_cost_inr"] == 2.3
    monkeypatch.setenv("IK_PRICE_DOC_INR", "not a number")
    assert retriever.ik_delta({}, {"doc_ok": 1})["ik_cost_inr"] == retriever.IK_PRICE_INR["doc"]


# ---------- the failure-mode taxonomy (pure) ----------

@pytest.mark.parametrize("rec_kw,pred_kw,want", [
    ({"expected_citation_status": F, "expected_precedent_status": "NOT_AUDITED"}, {"citation": V}, ("citation", "Hallucination Accepted")),
    ({}, {"citation": F, "precedent": "NOT_AUDITED"}, ("citation", "False Fabrication")),
    ({"expected_citation_status": M, "expected_precedent_status": "NOT_AUDITED"}, {"citation": V, "precedent": "NOT_AUDITED"},
     ("citation", "Distorted Holding Missed")),
    ({}, {"citation": M, "precedent": "NOT_AUDITED"}, ("citation", "False Contrary Ruling")),
    ({}, {"citation": R}, ("citation", "Holding Not Located")),
    ({}, {"citation": U, "precedent": "NOT_AUDITED"}, ("citation", "Judgment Not Read")),
    ({"expected_quotation_accuracy": "ALTERED"}, {"quotation": "VERBATIM"}, ("quotation", "Altered Quote Missed")),
    ({"expected_quotation_accuracy": "PARAPHRASED"}, {"quotation": "DISTORTED"}, ("quotation", "False Altered Quote")),
    ({"expected_precedent_status": "OVERRULED"}, {"precedent": NO_ADV}, ("precedent", "Dead Law Missed")),
    ({}, {"precedent": "OVERRULED"}, ("precedent", "False Adverse Treatment")),
    ({}, {"precedent": "NOT_CHECKED"}, ("precedent", "Not Measured: Treatment Not Checked")),
    ({"expected_flags": ["typo_pending"]}, {}, ("flags", "Flag Mismatch")),
])
def test_each_failure_gets_its_label(rec_kw, pred_kw, want):
    labels = evals.failure_modes(grade(record(**rec_kw), pred(**pred_kw)))
    assert want in labels
    assert all(label in tracing.FAILURE_MODES for _axis, label in labels)


def test_a_record_that_could_not_be_measured_has_one_label_not_one_per_axis():
    for citation, label in (("UNRESOLVED", "Not Measured: Unresolved"), ("ERROR", "Not Measured: Pipeline Error"),
                            ("EXTRACTION_MISSED", "Extraction Missed")):
        g = grade(record(), pred(citation=citation, precedent=citation if citation != "UNRESOLVED" else "NOT_AUDITED",
                                 quotation=citation if citation != "UNRESOLVED" else NA))
        assert evals.failure_modes(g) == [("record", label)]


def test_a_passing_record_has_no_failure_mode():
    assert evals.failure_modes(grade(record(), pred())) == []


def test_the_vocabulary_is_closed():
    assert len(tracing.FAILURE_MODES) == len(set(tracing.FAILURE_MODES)) and all(len(x) <= 40 for x in tracing.FAILURE_MODES)


# ---------- tracing.score: fixed vocabulary only, never free text ----------

def test_score_sends_numeric_boolean_and_known_categories(scores):
    with tracing.observation("evaluate-golden-record"):
        tracing.score("citation_accuracy", 0.5)
        tracing.score("critical_failure", 1, data_type="BOOLEAN")
        tracing.score("failure_mode", "Dead Law Missed", data_type="CATEGORICAL", score_id="t-fm-precedent")
    assert [(s["name"], s["value"], s["data_type"]) for s in scores] == [
        ("citation_accuracy", 0.5, "NUMERIC"), ("critical_failure", 1.0, "BOOLEAN"), ("failure_mode", "Dead Law Missed", "CATEGORICAL")]
    assert scores[2]["score_id"] == "t-fm-precedent"
    assert all(s.get("comment") is None and s.get("metadata") is None for s in scores)


@pytest.mark.parametrize("args,kw", [
    (("failure_mode", "Counsel misquoted Maneka Gandhi badly"), {"data_type": "CATEGORICAL"}),   # free text: never sent
    (("run_status", "Dead Law Missed"), {"data_type": "CATEGORICAL"}),                          # a label of another score
    (("Citation Accuracy", 1.0), {}),                                                           # not a score name
    (("citation_accuracy", math.nan), {}),
    (("citation_accuracy", "high"), {}),
    (("critical_failure", 0.5), {"data_type": "BOOLEAN"}),
    (("x", 1.0), {"data_type": "TEXT"}),
])
def test_score_drops_anything_outside_the_vocabulary(scores, args, kw):
    with tracing.observation("evaluate-golden-record"):
        tracing.score(*args, **kw)
    assert scores == []


def test_the_production_integrity_score_still_works(scores):
    with tracing.observation("run-verification"):
        tracing.score("integrity-score", 90)
    assert [(s["name"], s["value"], s["data_type"]) for s in scores] == [("integrity-score", 90.0, "NUMERIC")]


def test_a_score_config_id_comes_from_the_environment(scores, monkeypatch):
    monkeypatch.setenv("LANGFUSE_SCORE_CONFIG_FAILURE_MODE", "cfg-123")
    with tracing.observation("evaluate-golden-record"):
        tracing.score("failure_mode", "Dead Law Missed", data_type="CATEGORICAL")
        tracing.score("citation_accuracy", 1.0)
    assert scores[0]["config_id"] == "cfg-123" and scores[1].get("config_id") is None


def test_observed_is_an_observation_decorator_that_records_no_arguments(exporter):
    @tracing.observed("evaluate-golden-record", as_type="evaluator")
    def work(rec):
        return rec["input_text"].upper()
    assert work({"input_text": "SECRET-BRIEF-TEXT"}) == "SECRET-BRIEF-TEXT"
    s = by_name(exporter, "evaluate-golden-record")[0]
    assert s.attributes["langfuse.observation.type"] == "evaluator" and "SECRET-BRIEF-TEXT" not in everything(exporter)


# ---------- the golden runner: one trace per record, scores on it, the run summarised ----------

def _offline_run(ids=("CS-A01",), **kw):
    from tests.test_api import Client
    maneka = {"href": "https://indiankanoon.org/doc/1766147/", "title": "Maneka Gandhi vs Union Of India on 25 January, 1978",
              "body": "procedure must be fair, just and reasonable", "docsource": "Supreme Court of India"}
    judgment = ("Article 21 protects personal liberty. " * 20 + "The procedure must be right and just and fair and not arbitrary, fanciful or "
                "oppressive. " * 3 + "1978 SCC (1) 248")
    recs = {r["id"]: r for r in load_golden()}
    return evals.run_golden([recs[i] for i in ids], search_fn=lambda q: [maneka] if "Maneka" in q or "248" in q else [], client=Client(),
                            doc_fn=lambda url: judgment, citedby_fn=lambda q: [], **kw)


def test_every_span_of_a_record_nests_under_its_root_and_the_run_shares_one_session(scores, exporter):
    out = _offline_run(dataset_version="1.2.0")
    all_spans = spans(exporter)
    root = by_name(exporter, "evaluate-golden-record")[0]
    summary = by_name(exporter, "summarise-golden-run")[0]
    record_spans = [s for s in all_spans if s.context.trace_id == root.context.trace_id]
    assert len(record_spans) > 1                                                       # the pipeline's own spans are inside the record's trace
    assert {s.context.trace_id for s in all_spans} == {root.context.trace_id, summary.context.trace_id}
    assert all(s.attributes.get("session.id") == out["run_id"] for s in all_spans)
    assert "golden-eval" in root.attributes["langfuse.trace.tags"] and "golden-v1.2.0" in root.attributes["langfuse.trace.tags"]
    assert meta(root, "record") == "CS-A01" and meta(root, "determinism") == "model_dependent"
    assert meta(root, "ik_requests") == 0 and meta(root, "ik_cost_inr") == 0                # fakes: no IndianKanoon request was made


def test_the_record_scores_land_on_the_record_trace(scores, exporter):
    out = _offline_run()
    root = by_name(exporter, "evaluate-golden-record")[0]
    rec_trace = format(root.context.trace_id, "032x")
    mine = [s for s in scores if s["_trace"] == rec_trace]
    assert {s["name"] for s in mine} >= {"citation_accuracy", "quotation_accuracy", "precedent_accuracy", "critical_failure", "ik_cost_inr"}
    assert by(mine, "citation_accuracy")[0]["value"] == 1.0 and by(mine, "critical_failure")[0]["value"] == 0.0
    assert by(mine, "failure_mode") == []                                              # CS-A01 passes offline
    assert out["rows"][0]["grades"]["pass"] is True


def test_the_run_trace_carries_the_run_level_rates(scores, exporter):
    out = _offline_run(ids=("CS-A01", "CS-C07"))
    summary = by_name(exporter, "summarise-golden-run")[0]
    run = [s for s in scores if s["_trace"] == format(summary.context.trace_id, "032x")]
    names = {s["name"]: s["value"] for s in run}
    m = out["metrics"]
    assert names["all_axes_pass_rate"] == m["all_axes_pass_rate"] and names["dead_law_miss_rate"] == m["dead_law_miss_rate"]
    assert names["critical_case_pass_rate"] == m["critical"]["pass_rate"]
    assert names["critical_false_negative_rate"] == m["critical_false_negative_rate"]
    assert {"critical_failure_rate", "ik_cost_inr_total", "unmeasured_records"} <= set(names) and names["run_status"] == "Completed"


def test_a_failed_record_gets_its_categorical_mode_and_no_brief_text_leaves(scores, exporter, monkeypatch):
    rec = {r["id"]: r for r in load_golden()}["CS-A01"]
    real = evals.predict
    monkeypatch.setattr(evals, "predict", lambda r, *a: {**real(r, *a), "precedent": "OVERRULED"})   # a wrong adverse label
    _offline_run()
    fm = by(scores, "failure_mode")
    assert [s["value"] for s in fm] == ["False Adverse Treatment"] and fm[0]["score_id"].endswith("-fm-precedent")
    assert by(scores, "precedent_accuracy")[0]["value"] == 0.0
    text = everything(exporter) + json.dumps(scores, default=str)
    assert rec["input_text"][:60] not in text and "Maneka" not in json.dumps(scores, default=str)


def test_an_unmeasured_axis_is_never_scored_as_accuracy_zero(scores, exporter, monkeypatch):
    real = evals.predict
    monkeypatch.setattr(evals, "predict", lambda r, *a: {**real(r, *a), "precedent": "NOT_CHECKED"})   # e.g. the daily model cap
    out = _offline_run()
    assert by(scores, "precedent_accuracy") == [] and by(scores, "citation_accuracy")[0]["value"] == 1.0
    assert [s["value"] for s in by(scores, "failure_mode")] == ["Not Measured: Treatment Not Checked"]
    assert out["rows"][0]["grades"]["axes"]["precedent"]["outcome"] == "fail"           # the JSON grading is unchanged


def test_a_telemetry_failure_never_changes_a_grade(scores, monkeypatch):
    def boom(**kw):
        raise RuntimeError("ingestion down")
    monkeypatch.setattr(tracing._get(), "score_current_trace", boom)
    out = _offline_run()
    assert out["rows"][0]["grades"]["pass"] is True


# ---------- the JSON report is untouched ----------

ROW_KEYS = {"id", "bucket", "determinism", "tags", "critical", "expected", "predicted", "grades", "paused_for_brief", "error", "known_gap",
            "latency_ms"}


def test_without_langfuse_keys_the_rows_are_as_before_plus_the_ik_counts(monkeypatch):
    monkeypatch.delenv("LANGFUSE_PUBLIC_KEY", raising=False)
    monkeypatch.delenv("LANGFUSE_SECRET_KEY", raising=False)
    tracing.reset()
    out = _offline_run()
    assert set(out) == {"run_id", "rows", "metrics", "stopped"}
    row = out["rows"][0]
    assert set(row) == ROW_KEYS | {"ik_usage"}
    assert row["ik_usage"] == {"ik_requests": 0, "ik_search": 0, "ik_doc": 0, "ik_failed": 0, "ik_cost_inr": 0.0}
    assert out["metrics"] == evals.compute_golden_metrics(out["rows"])


def test_the_json_report_carries_the_same_run_id_as_the_langfuse_session(monkeypatch, tmp_path):
    report = tmp_path / "r.json"
    monkeypatch.setattr(evals, "_preflight", lambda: None)
    monkeypatch.setattr(evals, "run_golden", lambda records, **kw: {"run_id": "eval-x-1", "rows": [], "metrics": evals.compute_golden_metrics([]),
                                                                      "stopped": None})
    monkeypatch.setattr(sys, "argv", ["evals", "--ids", "CS-A01", "--out", str(report)])
    evals.main()
    data = json.loads(report.read_text())
    assert data["run_id"] == "eval-x-1" and set(data) == {"run_id", "rows", "metrics"}
