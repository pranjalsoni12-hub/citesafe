"""The PDF prints the whole Case Assist card: framing, advocate-style formulation, authority line, operative excerpt, the ready-to-insert draft
box, the disclaimer and the alternate authority. It never leaks markup and never repeats a passage the card above it already shows."""
import io

from pypdf import PdfReader

from src.report_pdf import build_pdf


def _card(kind="SCENARIO_B_REPLACEMENT", **kw):
    base = {"id": "k1", "type": kind, "is_premium_tier": False, "issue_or_ground_anchor": "coercion",
            "framing_reason": "The cited judgment does not state this principle. This authority does, in the passage below.",
            "advocate_style_formulation": "It is submitted that a supplementary agreement obtained under coercion is voidable.",
            "target_citation": {"case_name": "Alpha Infra Ltd. v. Beta Corp", "reporter": "(2012) 7 SCC 55", "court": "Supreme Court of India",
                                "bench_strength": "Three-Judge Bench", "pinpoint_paragraph": "21"},
            "operative_ratio_excerpt": "We hold that a settlement obtained under coercion & undue influence is voidable.",
            "ready_to_insert_draft_text": "A settlement obtained under coercion is voidable. See Alpha Infra Ltd. v. Beta Corp, (2012) 7 SCC 55 at para 21: <b>x</b>",
            "disclaimer": "Suggested from the court record for your due diligence: read the full judgment.",
            "actions": {"can_auto_replace": True, "can_copy": True},
            "alternates": [{"target_citation": {"case_name": "Gamma v. Delta", "reporter": "(2010) 3 SCC 9", "court": "Supreme Court of India"},
                            "operative_ratio_excerpt": "Consent induced by coercion is not free consent.",
                            "ready_to_insert_draft_text": "Consent induced by coercion is not free. See Gamma v. Delta, (2010) 3 SCC 9."}]}
    return {**base, **kw}


def _run(card, **extra):
    v = {"id": "c1", "verdict": "RATIO_UNCONFIRMED", "citation": "(2005) 4 SCC 100", "case_name": "Union Builders v. State", "title": "Union Builders v. State",
         "claim": "A supplementary agreement signed under coercion does not bar claims.", "reason": "x", "url": "https://indiankanoon.org/doc/1/",
         "court": "Supreme Court of India", "serial_no": 1, "actual_holding": None, "evidence": {}, "case_assist": [card], **extra}
    return {"run_id": "r1", "created_at": "2026-10-04 10:00:00", "title": "t", "citations_total": 1, "status": "completed", "verdicts": [v],
            "unresolved": [], "summary": {"score": 50, "good": 0, "misquoted": 0, "fabricated": 0}, "mode": "full"}


def _text(run):
    return "\n".join(p.extract_text() for p in PdfReader(io.BytesIO(build_pdf(run))).pages)


def test_the_whole_card_is_printed():
    t = " ".join(_text(_run(_card())).split())
    for part in ("It is submitted that a supplementary agreement obtained under coercion is voidable.", "Ready to insert",
                 "A settlement obtained under coercion is voidable. See Alpha Infra Ltd. v. Beta Corp, (2012) 7 SCC 55 at para 21",
                 "Alpha Infra Ltd. v. Beta Corp", "(2012) 7 SCC 55", "Three-Judge Bench", "para 21",
                 "We hold that a settlement obtained under coercion & undue influence is voidable.",
                 "Suggested from the court record for your due diligence", "Another authority", "Gamma v. Delta",
                 "Consent induced by coercion is not free. See Gamma v. Delta, (2010) 3 SCC 9."):
        assert part in t, part


def test_markup_in_a_draft_never_leaks_or_breaks_the_page():
    t = _text(_run(_card()))
    assert "&amp;" not in t and "&lt;" not in t and "&gt;" not in t   # drafted text is escaped, then shown as the literal characters it contains
    assert "<b>x</b>" in " ".join(t.split())


def test_scenario_a_is_labelled_and_has_no_drawer():
    t = " ".join(_text(_run(_card("SCENARIO_A_PINPOINT", alternates=[], disclaimer=None))).split())
    assert "Closest operative passage" in t or "Case Assist" in t
    assert "Another authority" not in t and "due diligence" not in t


def test_a_pinpoint_equal_to_the_closest_passage_is_shown_once():
    passage = "We hold that the limitation accrues only when the account is closed and the final bill is settled."
    run = _run(_card("SCENARIO_A_PINPOINT", alternates=[], disclaimer=None, operative_ratio_excerpt=passage),
               judgment_holding_snippet=passage, source_anchor={"para": 14, "line": 1})
    assert " ".join(_text(run).split()).count(passage) == 1


def test_a_verdict_without_cards_prints_nothing_extra():
    t = _text(_run(_card()) | {})   # sanity: builds
    run = _run(_card())
    run["verdicts"][0]["case_assist"] = []
    assert "Ready to insert" not in _text(run) and t


def test_hygiene_notes_page_lists_findings_and_is_absent_when_there_are_none():
    run = _run(_card())
    run["hygiene"] = [{"kind": "placeholder", "severity": "high", "text": "[insert date]", "location": "Para 3, Line 2", "suggestion": "Fill in or delete this placeholder before filing."},
                      {"kind": "statute_format", "severity": "low", "text": "Sec. 34", "location": None, "suggestion": 'Write "Section 34".'}]
    t = " ".join(_text(run).split())
    assert "Brief Hygiene Notes" in t and "[insert date]" in t and "Para 3, Line 2" in t and 'Write "Section 34".' in t and "never changed" in t
    assert "Brief Hygiene Notes" not in _text(_run(_card()))


def test_an_unconfirmed_card_with_no_authority_prints_the_uniform_banner():
    from src.case_assist import NO_AUTHORITY_NOTICE
    run = _run(_card())
    run["verdicts"][0].update({"case_assist": [], "case_assist_status": "none", "case_assist_notice": NO_AUTHORITY_NOTICE})
    t = " ".join(_text(run).split())
    assert "RECOMMENDED AUTHORITIES" in t and NO_AUTHORITY_NOTICE in t and "Ready to insert" not in t


def test_unconfirmed_block_two_is_the_verification_audit_with_the_reason_and_the_passage_beneath():
    from src.verifier import make_audit
    anchor = {"para": 9, "line": 2}
    audit = make_audit("UNCONFIRMED", "COUNSEL_SUBMISSION", anchor, "Limitation runs from the date of refusal.")
    run = _run(_card("SCENARIO_B_REPLACEMENT"), audit=audit, judgment_holding_snippet="Limitation runs from the date of refusal.", source_anchor=anchor)
    t = " ".join(_text(run).split())
    assert "VERIFICATION AUDIT" in t and "WHAT THIS JUDGMENT ACTUALLY RULED" not in t and "Actual Ratio Decidendi" not in t
    assert "appears in Para 9, Line 2 as a submission by counsel, but was not adopted as a finding by the Court." in t
    assert t.index("VERIFICATION AUDIT") < t.index("Closest passage in the judgment") < t.index("Limitation runs from the date of refusal.")


def test_a_verified_card_states_the_principle_was_verified_in_judicial_reasoning():
    from src.verifier import make_audit
    v = {"id": "c1", "verdict": "VERIFIED_GOOD_LAW", "citation": "(2009) 1 SCC 267", "case_name": "A v. B", "title": "A v. B", "claim": "x", "reason": "The court held x.",
         "url": "https://indiankanoon.org/doc/1/", "court": "Supreme Court of India", "serial_no": 1, "evidence": {"quotation_accuracy": "paraphrased"},
         "audit": make_audit("VERIFIED", "ADOPTED", {"para": 31, "line": 11}, "It is still open to the appellant to lead evidence.")}
    t = " ".join(_text({**_run(_card()), "verdicts": [v]}).split())
    assert "Principle Verified in Judicial Reasoning" in t and "Para 31, Line 11" in t and "Court Held:" in t


def test_replacement_authorities_print_a_clickable_indiankanoon_link():
    run = _run(_card())
    run["verdicts"][0]["case_assist"][0]["target_citation"]["url"] = "https://indiankanoon.org/doc/77/"
    pdf = build_pdf(run)
    assert b"https://indiankanoon.org/doc/77/" in pdf or "View on IndianKanoon" in " ".join(_text(run).split())
