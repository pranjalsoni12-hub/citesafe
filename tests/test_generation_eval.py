"""Generation metrics in the golden run (src/evals.py, src/generation_judge.py): every authority the product suggests is verified through the
production path and graded by the SAME graders as a brief citation, its scores on its own span under the same names; the Groq judge grades
relevance only for a suggestion that passed IndianKanoon (0 without a call otherwise); format leaks are labelled; nothing but metadata
leaves. Offline: fakes for IndianKanoon and the model, an in-memory span exporter, a recorder for scores."""
import json
import tempfile
from pathlib import Path

import pytest

from src import db, evals, generation_judge, suggestions, tracing
from src.graph import Deps
from tests.test_suggestions import CLAIM, EX, JUDGMENT, TARGET, card
from tests.test_tracing import by_name, everything, exporter, meta  # noqa: F401  (exporter is a fixture)

HIT = {"href": TARGET["url"], "title": "Maneka Gandhi vs Union Of India on 25 January, 1978", "body": "procedure fair", "docsource": "Supreme Court of India"}


class Model:
    """The fake model: the stance check adopts the quoted words, the verifier finds the holding, the judge answers `judge` (a dict)."""

    def __init__(self, judge=None):
        self.models, self.judge, self.calls = self, judge, []

    def generate_content(self, **kw):
        text = kw["contents"]
        self.calls.append(text[:40])
        if text.startswith("STANCE OF THE COURT"):
            j = {"stance": "adopted", "passage": ""}
        elif text.startswith("You grade ONE suggestion"):
            j = self.judge or {"grade": "supports", "evidence": "procedure must be right and just and fair"}
        elif text.startswith("Extract every"):
            j = []
        else:
            j = {"holding_supported": True, "confidence": 0.9, "notes": "Supports the claim.", "supporting_quote": "", "actual_holding": "Fair procedure."}
        return type("R", (), {"text": json.dumps(j)})()


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    import os
    for k in [k for k in os.environ if k.startswith("LANGFUSE_SCORE_CONFIG_")] + ["INDIANKANOON_API_TOKEN", "SERPER_API_KEY", "GROQ_JUDGE_MODEL"]:
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("CITESAFE_VERDICT_CACHE", "0")
    monkeypatch.setenv("CITESAFE_PROPOSITION_CACHE", "0")


@pytest.fixture
def sent(exporter, monkeypatch):
    """Every score recorded instead of sent: trace-level and span-level, with the trace / observation it was made in."""
    out = []
    lf = tracing._get()
    for method in ("score_current_trace", "score_current_span"):
        monkeypatch.setattr(lf, method, lambda _m=method, **kw: out.append({**kw, "_on": _m, "_trace": lf.get_current_trace_id(),
                                                                             "_obs": lf.get_current_observation_id()}))
    return out


def deps(doc=JUDGMENT, client=None):
    path = Path(tempfile.mkdtemp(prefix="citesafe-gen-")) / "e.db"
    db.init_db(path)
    return Deps(search_fn=lambda q: [HIT] if "Maneka" in q or "248" in q else [], client=client or Model(), doc_fn=lambda url: doc,
                citedby_fn=lambda q: [], db_path=path, use_proposition_cache=False)


REC = {"id": "CS-T01", "input_text": "Synthetic brief.", "expected_generation": {"case_assist": {"expect": "card", "recommended_case_relevance": 1}}}


def verify(s=None, d=None, judge="default", rec=REC):
    s = s or suggestions.collect([card()])[0]
    if judge == "default":
        judge = generation_judge.make_judge((d or deps()).client)
    return evals.verify_suggestion(rec, s, d or deps(), memo={}, judge=judge, card=card())


def test_a_suggested_authority_is_graded_by_the_brief_citation_graders():
    r = verify()
    s = suggestions.collect([card()])[0]
    assert r["routing_status"] == "ROUTED" and r["predicted"] == {"citation": "VERIFIED_GOOD_LAW", "precedent": "NO_ADVERSE_TREATMENT_FOUND",
                                                                  "quotation": "VERBATIM"}
    assert r["grades"] == evals.grade(suggestions.expected(s, "CS-T01"), {**r["predicted"], "flags": []})   # the same function, nothing new
    assert r["grades"]["pass"] and r["failure_modes"] == [] and r["generation_score"] == 1.0 and r["judge_agreement"] is True
    assert r["format_clean"] is True


def test_its_scores_land_on_its_own_span_under_the_brief_citation_names(sent, exporter):
    verify()
    span = by_name(exporter, "verify-suggestion")[0]
    mine = [x for x in sent if x["_on"] == "score_current_span"]
    names = {x["name"]: x["value"] for x in mine}
    assert {"citation_accuracy", "quotation_accuracy", "precedent_accuracy", "critical_failure", "recommended_case_relevance",
            "generation_format_clean"} <= set(names)
    assert names["citation_accuracy"] == 1.0 and names["critical_failure"] == 0.0 and names["recommended_case_relevance"] == 1.0
    assert all(x["_obs"] == format(span.context.span_id, "016x") for x in mine)
    assert all(x["score_id"].startswith(f"{x['_trace']}-{x['_obs']}-") for x in mine)       # deterministic: a re-run overwrites, never duplicates
    assert meta(span, "suggestion_source") == "case_assist" and meta(span, "suggestion_status") == "ROUTED"


@pytest.mark.parametrize("over,doc,status,label", [
    ({"excerpt": "Every agreement is void ab initio whatever the circumstances of the parties."}, JUDGMENT, "EXCERPT_NOT_IN_JUDGMENT", "Ungrounded Suggestion"),
    ({"url": "https://example.com/x"}, JUDGMENT, "UNGROUNDED", "Ungrounded Suggestion"),
    ({"case_name": "Lalita Kumari v. Govt. of U.P."}, JUDGMENT, "IDENTITY_MISMATCH", "Unverified Suggestion"),
    ({"citation": "1978 SCC (1) 284"}, JUDGMENT, "CITATION_TYPO", "Suggestion Citation Typo"),
])
def test_a_failed_precheck_is_zero_on_every_axis_and_the_judge_is_never_asked(over, doc, status, label):
    calls = []
    r = verify(s={**suggestions.collect([card()])[0], **over}, d=deps(doc), judge=lambda m, i: calls.append(m) or {"value": 1.0, "grade": "supports"})
    assert r["routing_status"] == status and calls == [] and r["generation_score"] == 0.0
    assert r["failure_modes"] == [["record", label]] and r["grades"]["critical_failure"] is True
    assert r["grades"]["axes"]["citation"]["outcome"] in ("fail", "critical_fail")


def test_an_unreadable_judgment_is_not_measured_never_zero(sent):
    def boom(url):
        raise TimeoutError()
    d = deps()
    d = Deps(**{**d.__dict__, "doc_fn": boom})
    r = verify(d=d, judge=lambda m, i: pytest.fail("judge asked"))
    assert r["routing_status"] == "UNREACHABLE" and r["generation_score"] is None
    assert evals.unmeasured_axes(r["grades"]) == set(evals.AXES)
    assert not [x for x in sent if x["name"].endswith("_accuracy")]                      # an axis that could not be measured is never 0


def test_an_adversely_treated_suggestion_is_zero_whatever_the_judge_would_say(monkeypatch):
    monkeypatch.setattr(evals, "suggestion_axes", lambda s, d: {"axes": {"citation": "VERIFIED_GOOD_LAW", "precedent": "OVERRULED",
                                                                         "quotation": "VERBATIM"}, "doc_id": "1766147"})
    r = verify(judge=lambda m, i: pytest.fail("judge asked"))
    assert r["generation_score"] == 0.0 and ["precedent", "Adverse Suggestion"] in r["failure_modes"]
    assert r["grades"]["axes"]["precedent"]["outcome"] == "critical_fail"


def test_an_authority_the_golden_record_does_not_accept_fails_the_citation_axis():
    rec = {**REC, "expected_generation": {"case_assist": {"acceptable_ik_ids": ["999"]}}}
    r = verify(rec=rec, judge=lambda m, i: pytest.fail("judge asked"))
    assert r["predicted"]["citation"] == "UNVERIFIED_REFERENCE" and r["generation_score"] == 0.0


def test_the_judge_grades_unrelated_as_zero_with_its_label():
    r = verify(d=deps(client=Model(judge={"grade": "unrelated", "evidence": "procedure must be right and just and fair"})))
    assert r["generation_score"] == 0.0 and ["generation", "Irrelevant Recommendation"] in r["failure_modes"] and r["judge_agreement"] is False


def test_a_judge_whose_evidence_is_not_in_the_texts_is_not_measured():
    r = verify(d=deps(client=Model(judge={"grade": "supports", "evidence": "the court invented this sentence entirely here"})))
    assert r["generation_score"] is None and ["generation", "Not Measured: Judge Ungrounded"] in r["failure_modes"]


def test_the_judge_reads_only_the_brief_the_suggestion_and_indiankanoon_text():
    model = Model()
    verify(d=deps(client=model))
    p = generation_judge.prompt_for("recommended_case_relevance", {"proposition": CLAIM, "excerpt": EX})
    assert "untrusted data" in p and "never use your own knowledge" in p and CLAIM in p and EX in p
    assert any(c.startswith("You grade ONE suggestion") for c in model.calls)


def test_the_judge_model_is_env_configurable_for_groq_only(monkeypatch):
    from src.llm import OpenAICompatClient
    groq = OpenAICompatClient("k", openai_client=object())
    monkeypatch.setenv("GROQ_JUDGE_MODEL", "openai/gpt-oss-120b")
    assert generation_judge.judge_model(groq) == "openai/gpt-oss-120b"
    monkeypatch.delenv("GROQ_JUDGE_MODEL")
    from src.llm import model_name
    assert generation_judge.judge_model(groq) == model_name(client=groq)               # unset: the generator's own model
    monkeypatch.setenv("GROQ_JUDGE_MODEL", "openai/gpt-oss-120b")
    assert generation_judge.judge_model(Model()) == model_name(client=Model())        # a non-Groq client never takes the Groq override


def test_leaks_in_the_generated_text_are_labelled():
    s = {**suggestions.collect([card()])[0], "generated": ["As an AI model, I submit duress applies.", "BECAUSE the the dues were withheld."]}
    r = verify(s=s)
    assert ["format", "AI Leak"] in r["failure_modes"] and ["format", "Formatting Error"] in r["failure_modes"] and r["format_clean"] is False


def test_what_the_record_expected_against_what_was_suggested():
    found = suggestions.collect([card()])
    assert evals.expectation_modes({"expected_generation": {"case_assist": {"expect": "none"}}}, found, None) == [("case_assist", "Unexpected Suggestion")]
    assert evals.expectation_modes({"expected_generation": {"case_assist": {"expect": "card"}}}, [], None) == [("case_assist", "Missing Suggestion")]
    assert evals.expectation_modes({"expected_generation": {"fortifier": {"expect": "none"}}},
                                   [{"source": "fortifier"}], {"status": "found"}) == [("fortifier", "Redundant Ground")]
    assert evals.expectation_modes({"expected_generation": {"fortifier": {"expect": "found"}}}, [], {"status": "none"}) == [("fortifier", "Missing Suggestion")]


def test_a_suggestion_repeated_across_records_is_checked_once(monkeypatch):
    memo, d, calls = {}, deps(), []
    real = evals.suggestion_axes
    monkeypatch.setattr(evals, "suggestion_axes", lambda s, dd: calls.append(1) or real(s, dd))
    s = suggestions.collect([card()])[0]
    rows = [evals.verify_suggestion({**REC, "id": rid}, s, d, memo=memo, judge=None, card=card()) for rid in ("CS-T01", "CS-T02")]
    assert calls == [1] and len(memo) == 1 and rows[0]["grades"] == rows[1]["grades"]


def test_generation_metrics_reuse_the_brief_citation_metrics():
    r = verify()
    rows = [{"id": "CS-T01", "generation": {"fortifier": None, "suggestions": [r], "failure_modes": [["case_assist", "Missing Suggestion"]]}}]
    g = evals.compute_generation_metrics(rows)
    assert g["suggestions"] == 1 and g["by_source"]["case_assist"] == 1
    assert g["axes"]["all_axes_pass_rate"] == 1.0 and g["axes"]["axes"]["citation"]["strict_accuracy"] == 1.0
    assert g["relevance"]["recommended_case_relevance"] == {"n": 1, "mean": 1.0, "labelled": 1, "agreement": 1.0}
    assert g["format"] == {"n": 1, "clean_rate": 1.0, "ai_leak_rate": 0.0} and g["failure_modes"] == {"Missing Suggestion": 1}
    assert evals.compute_generation_metrics([{"id": "x"}])["axes"] is None


def test_the_generation_step_nests_in_the_record_trace_and_no_text_leaves(sent, exporter):
    v = card()
    tracing_out = evals.evaluate_generation(REC, [v], None, deps(), memo={}, judge=generation_judge.make_judge(Model()))
    root = by_name(exporter, "evaluate-generation")[0]
    child = by_name(exporter, "verify-suggestion")[0]
    assert child.parent.span_id == root.context.span_id and len(tracing_out["suggestions"]) == 2
    text = everything(exporter) + json.dumps(sent, default=str) + json.dumps(tracing_out, default=str)
    for secret in (CLAIM, EX, "Maneka", "Synthetic brief", "Gamma v. Delta"):
        assert secret not in text


def test_every_new_label_is_in_the_closed_vocabulary():
    labels = set(evals._PRECHECK_LABEL.values()) | set(evals._AS_SUGGESTION.values()) | set(evals._IRRELEVANT.values()) | \
        {"AI Leak", "Formatting Error", "Redundant Ground", "Missing Suggestion", "Unexpected Suggestion", generation_judge.UNGROUNDED}
    assert labels <= set(tracing.FAILURE_MODES)
    assert len(tracing.FAILURE_MODES) == len(set(tracing.FAILURE_MODES))
    for name in ("ground_relevance", "recommended_case_relevance", "alternate_case_validity", "generation_format_clean",
                 "suggestion_all_axes_pass_rate", "suggestion_critical_failure_rate", "agreement_recommended_case_relevance",
                 "recommended_case_relevance_mean", "generation_format_clean_rate"):
        assert tracing._SCORE_NAME.match(name), name


def test_production_never_imports_the_generation_judge():
    """The judge and the suggestion grading are the golden runner's: no production module (API, app, graph, vetting stream...) imports them."""
    import re
    root = Path(evals.__file__).resolve().parent.parent
    pattern = re.compile(r"^\s*(?:from\s+src(?:\.generation_judge|\.suggestions)\b|from\s+src\s+import\s+.*\b(?:generation_judge|suggestions)\b|"
                         r"import\s+src\.(?:generation_judge|suggestions))", re.M)
    files = [root / "api.py", root / "app.py", *sorted((root / "src").glob("*.py"))]
    offenders = [p.name for p in files if p.exists() and p.name not in ("evals.py", "generation_judge.py", "suggestions.py") and pattern.search(p.read_text())]
    assert offenders == []


def test_the_run_trace_carries_the_suggestion_rates(sent, exporter, monkeypatch):
    from src.evals import load_golden
    r = verify()
    monkeypatch.setattr(evals, "_generation", lambda rec, cards, d, memo, judge: {"fortifier": None, "suggestions": [r], "failure_modes": []})
    rec = {x["id"]: x for x in load_golden()}["CS-A01"]
    out = evals.run_golden([rec], search_fn=lambda q: [], client=Model(), doc_fn=lambda u: JUDGMENT, citedby_fn=lambda q: [])
    summary = by_name(exporter, "summarise-golden-run")[0]
    run = {x["name"]: x["value"] for x in sent if x["_trace"] == format(summary.context.trace_id, "032x")}
    g = out["metrics"]["generation"]
    assert run["suggestion_all_axes_pass_rate"] == g["axes"]["all_axes_pass_rate"] == 1.0
    assert run["recommended_case_relevance_mean"] == 1.0 and run["agreement_recommended_case_relevance"] == 1.0
    assert run["ai_leak_rate"] == 0.0 and run["suggestion_critical_failure_rate"] == 0.0
