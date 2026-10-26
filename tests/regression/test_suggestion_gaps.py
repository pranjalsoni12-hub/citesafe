"""Every AI-suggested authority says whether its later treatment was checked and is never shown when adversely treated; model output never
carries a drafting tool's leftovers (tests/regression/cases.py SUGGESTION_GAP_CASES, GENERATED_LEAK_CASES). Offline: fakes only."""
import pytest

from src import authority_auditor, hygiene, premium_fortifier as pf, vetstream
from src.graph import Deps
from tests.regression.cases import GENERATED_LEAK_CASES, SUGGESTION_GAP_CASES
from tests.regression.test_premium_fortifier import AUTH, GROUND, PETITION

REPLACEMENT = {"id": "c1", "type": "SCENARIO_B_REPLACEMENT", "target_citation": {"case_name": "Alpha Infra Ltd. v. Beta Corp", "reporter": "(2019) 7 SCC 55",
                                                                                "court": "Supreme Court of India", "url": "https://indiankanoon.org/doc/77/"},
               "operative_ratio_excerpt": "A person may sometimes have to succumb to the pressure of the other party.", "ready_to_insert_draft_text": "x",
               "alternates": []}
ALTERNATE = {"target_citation": {"case_name": "Gamma Ltd. v. Delta", "reporter": "(2020) 1 SCC 9", "court": "Supreme Court of India",
                                 "url": "https://indiankanoon.org/doc/88/"},
             "operative_ratio_excerpt": "Economic duress vitiates consent.", "ready_to_insert_draft_text": "y"}


def _fortifier(answer):
    audit = None if answer is None else (lambda v: {"treatment_status": answer})
    return pf.fortify(PETITION, [{"case_name": "X v. Y", "claim": "z", "verdict": "VERIFIED_GOOD_LAW", "url": "https://indiankanoon.org/doc/1/"}],
                      ground_fn=lambda d, p, *f: dict(GROUND), draft_fn=None, support_fn=lambda *a: [AUTH], audit_fn=audit)


def _assist(monkeypatch, answer, alternates=()):
    card = {**REPLACEMENT, "alternates": [dict(a) for a in alternates]}

    def resolve(v, **kw):
        v.update(case_assist=[dict(card)], case_assist_status="found")
        return v
    monkeypatch.setattr(vetstream, "resolve_assist", resolve)
    monkeypatch.setattr(authority_auditor, "audit", lambda v, **kw: None if answer is None else {"treatment_status": answer})
    deps = Deps(search_fn=lambda q: [], doc_fn=lambda u: "text", citedby_fn=(lambda q: []) if answer is not None else None)
    return vetstream.assist_checked({"id": "v1", "verdict": "RATIO_UNCONFIRMED", "claim": "Duress vitiates consent.", "url": "https://indiankanoon.org/doc/1/"}, deps)


@pytest.mark.parametrize("case", SUGGESTION_GAP_CASES, ids=[c[0] for c in SUGGESTION_GAP_CASES])
def test_every_suggested_authority_says_whether_its_later_treatment_was_checked(case, monkeypatch):
    _, producer, answer, expected = case
    if producer == "fortifier":
        r = _fortifier(answer)
        assert r["status"] == "found" and r["block"]["audit_status"] == expected
    elif producer == "case_assist":
        v = _assist(monkeypatch, answer)
        if expected == "dropped":
            assert v["case_assist"] == [] and v["case_assist_status"] == "none"
        else:
            assert v["case_assist"][0]["audit_status"] == expected
    else:
        support = lambda claim, name, exclude: [AUTH]   # noqa: E731
        monkeypatch.setattr(authority_auditor, "audit", lambda v, **kw: None)   # the candidate's own audit could not run
        alt = authority_auditor._supporting({"case_name": "X v. Y"}, "Duress vitiates consent.", support, doc_fn=lambda u: "",
                                            search_fn=lambda q: [], judge_fn=None, today="2026-10-27", exclude=set())
        assert alt is not None and alt["audit_status"] == expected and "no adverse treatment found" not in alt["reason_to_substitute"]


def test_an_overruled_replacement_gives_way_to_its_checked_alternate(monkeypatch):
    answers = {"https://indiankanoon.org/doc/77/": "OVERRULED", "https://indiankanoon.org/doc/88/": "NO_ADVERSE_TREATMENT_FOUND"}
    card = {**REPLACEMENT, "alternates": [dict(ALTERNATE)]}

    def resolve(v, **kw):
        v.update(case_assist=[dict(card)], case_assist_status="found")
        return v
    monkeypatch.setattr(vetstream, "resolve_assist", resolve)
    monkeypatch.setattr(authority_auditor, "audit", lambda v, **kw: {"treatment_status": answers[v["url"]]})
    deps = Deps(search_fn=lambda q: [], doc_fn=lambda u: "text", citedby_fn=lambda q: [])
    v = vetstream.assist_checked({"id": "v1", "verdict": "RATIO_UNCONFIRMED", "claim": "Duress vitiates consent.", "url": "https://indiankanoon.org/doc/1/"}, deps)
    [c] = v["case_assist"]
    assert c["target_citation"]["url"] == "https://indiankanoon.org/doc/88/" and c["audit_status"] == "checked" and c["alternates"] == []


@pytest.mark.parametrize("case", GENERATED_LEAK_CASES, ids=[c[0] for c in GENERATED_LEAK_CASES])
def test_generated_text_is_scanned_for_leaks_and_broken_formatting(case):
    _, text, excerpt, kinds = case
    found = {f["kind"] for f in hygiene.scan_generated(text, exempt=[excerpt] if excerpt else ())}
    assert kinds <= found and (found == set() if not kinds else True)
    assert hygiene.leaks(text, exempt=[excerpt] if excerpt else ()) == bool(kinds)


def test_a_leaking_model_draft_falls_back_to_the_template():
    leaking = lambda fmt, g, a: f'THAT as an AI model I submit duress applies.\n\nBECAUSE the Court held "{AUTH["excerpt"]}"'   # noqa: E731
    b = pf.fortify(PETITION, [], ground_fn=lambda d, p, *f: dict(GROUND), draft_fn=leaking, support_fn=lambda *a: [AUTH], audit_fn=None)["block"]
    assert "as an AI" not in b["mogha_drafted_block"] and pf.format_ok(b["mogha_drafted_block"], "pleading")


def test_a_leaking_case_assist_draft_falls_back_to_the_verbatim_template():
    from src import case_assist
    excerpt = "A person may sometimes have to succumb to the pressure of the other party."
    target = {"case_name": "Alpha Infra Ltd. v. Beta Corp", "reporter": "(2019) 7 SCC 55"}
    leaking = lambda c, e, t: {"formulation": "**Submission:** duress applies.", "draft": f'Here is the draft: "{excerpt}"'}   # noqa: E731
    d = case_assist._drafted("Duress vitiates consent.", excerpt, target, leaking)
    assert d == case_assist._template("Duress vitiates consent.", target, excerpt)


def test_a_leaking_later_treatment_summary_is_not_shown():
    excerpt = "The earlier view that the agreement binds the contractor is overruled; consent obtained by withholding admitted dues is not free."
    held = "As an AI model, the later court overruled the earlier view that the agreement binds the contractor."
    assert authority_auditor.later_treatment("OVERRULED", {"later_court_held": held, "_excerpt": excerpt}) is None
    ok = authority_auditor.later_treatment("OVERRULED", {"later_court_held": "The later court overruled the earlier view that the agreement binds the contractor.",
                                                         "effect_on_you": "**Do not** cite it.", "_excerpt": excerpt})
    assert ok is not None and ok["effect"] == ""


def test_the_pdf_says_when_a_suggested_authoritys_later_treatment_was_not_checked():
    from src.report_labels import NOT_CHECKED
    from tests.regression.test_case_assist_pdf import _card, _run, _text
    flat = lambda run: " ".join(_text(run).split())   # noqa: E731
    assert NOT_CHECKED in flat(_run(_card(audit_status="not_checked")))
    assert NOT_CHECKED not in flat(_run(_card(audit_status="checked")))
    alt = {"treatment_status": "CAUTION_DISTINGUISHED", "treatment_label": "Distinguished", "status_analysis": "A later court distinguished it.",
           "better_alternative": {"case_name": "Gamma v. Delta", "citation": "(2010) 3 SCC 9", "url": "https://indiankanoon.org/doc/9/",
                                  "bench_metric": "Supreme Court of India", "reason_to_substitute": "A larger bench states it.", "audit_status": "not_checked"}}
    assert NOT_CHECKED in flat(_run(_card(), authority_audit=alt, authority_audit_status="done"))
    run = _run(_card(audit_status="checked"))
    run["fortifier"] = {"status": "found", "block": {"identified_missing_gap": "Economic duress", "recommended_authority_name": "Alpha v. Beta",
                                                     "authority_excerpt": "A person may have to succumb.", "mogha_drafted_block": "THAT x.\n\nBECAUSE y.",
                                                     "insertion_point_in_draft": "After para 2", "audit_status": "not_checked"}}
    assert NOT_CHECKED in flat(run)
