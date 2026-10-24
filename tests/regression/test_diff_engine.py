"""Quote grounding and redline: deterministic, local, no model. A quote's status is evidence; the verdict stays with the rubric."""
import re
import time

import pytest

from src.diff_engine import (ALTERED_AT, VERBATIM_AT, anchor_of, best_match, classify_quote, holding_snippet, tokenize, word_diff)

JUDGMENT = (
    "Maneka Gandhi vs Union Of India on 25 January, 1978\n\nJUDGMENT\n\n"
    "(1) This petition challenges the impounding of the passport of the petitioner.\n\n"
    "(2) The expression personal liberty in Article 21 is of the widest amplitude and covers a variety of rights.\n"
    "Some of them have been raised to the status of distinct fundamental rights.\n\n"
    "(3) The procedure prescribed by law must be fair, just and reasonable, not fanciful, oppressive or arbitrary.\n\n"
    + "(4) The Court considered the submissions at some length and reserved its reasons. " * 400)
QUOTE = "The procedure prescribed by law must be fair, just and reasonable, not fanciful, oppressive or arbitrary"


def test_thresholds_are_exactly_95_and_40():
    assert (VERBATIM_AT, ALTERED_AT) == (0.95, 0.40)
    assert [classify_quote(r) for r in (1.0, 0.95, 0.949, 0.40, 0.399, 0.0)] == ["verbatim", "verbatim", "altered", "altered", "distorted", "distorted"]


def test_an_exact_quote_is_verbatim_and_located():
    m = best_match(QUOTE, JUDGMENT)
    assert m.ratio == 1.0 and classify_quote(m.ratio) == "verbatim"
    assert JUDGMENT[m.start:m.end].startswith("procedure prescribed") or JUDGMENT[m.start:m.end].startswith("The procedure")
    a = anchor_of(JUDGMENT, m.start, "Supreme Court of India")
    assert a == {"para": 3, "line": 1, "court": "Supreme Court of India", "heading": None, "relative": None}


def test_case_punctuation_and_quote_style_are_not_differences():
    m = best_match("“THE PROCEDURE prescribed by law MUST be fair — just and reasonable; not fanciful, oppressive or arbitrary.”", JUDGMENT)
    assert m.ratio >= 0.95


def test_one_changed_word_is_one_deletion_and_one_insertion():
    brief = QUOTE.replace("fair, just and reasonable", "fair, just and lawful")
    m = best_match(brief, JUDGMENT)
    assert 0.40 <= m.ratio < 0.95 + 0.0001 and classify_quote(m.ratio) in ("altered", "verbatim")
    ops, html_ = word_diff(brief, m.passage)
    assert [o["op"] for o in ops if o["op"] != "equal"] == ["del", "ins"]
    assert next(o["text"] for o in ops if o["op"] == "del").strip(",") == "reasonable,".strip(",")
    assert next(o["text"] for o in ops if o["op"] == "ins").strip(",") == "lawful"
    assert html_.count("<del ") == 1 and html_.count("<ins ") == 1
    assert 'class="diff-del bg-red-100 text-red-700 line-through px-1 rounded"' in html_
    assert 'class="diff-ins bg-emerald-100 text-emerald-800 underline font-medium px-1 rounded"' in html_


def test_omitted_and_added_words():
    ops, _ = word_diff("The procedure must be fair and reasonable", "The procedure prescribed by law must be fair, just and reasonable")
    assert [o["op"] for o in ops] == ["equal", "del", "equal", "del", "equal"] or "del" in [o["op"] for o in ops]
    assert not any(o["op"] == "ins" for o in ops)
    ops, _ = word_diff("The procedure must be plainly fair", "The procedure must be fair")
    assert [(o["op"], o["text"]) for o in ops if o["op"] != "equal"] == [("ins", "plainly")]


def test_a_wholly_invented_quote_is_distorted():
    m = best_match("The depreciation allowance accrues on the written down value of machinery owned by the assessee", JUDGMENT)
    assert classify_quote(m.ratio) == "distorted" and m.ratio < 0.40


def test_xss_is_escaped_in_html_and_never_trusted_in_ops():
    brief = 'procedure <script>alert(1)</script> must be fair "onerror=x"'
    source = 'procedure <img src=x onerror=alert(2)> must be fair'
    ops, h = word_diff(brief, source)
    assert "<script" not in h and "<img" not in h and "&lt;script&gt;" in h and "&lt;img" in h
    assert "&quot;onerror=x&quot;" in h
    assert re.sub(r"</?(?:del|ins)[^>]*>", "", h).count("<") == 0                 # nothing but our own two tags survives
    assert any("<script>" in o["text"] for o in ops)                              # ops stay raw text: React escapes them as text nodes


def test_verbatim_and_paraphrase_inputs_have_no_markup_noise():
    ops, h = word_diff(QUOTE, QUOTE)
    assert [o["op"] for o in ops] == ["equal"] and "<del" not in h and "<ins" not in h


def test_matching_is_deterministic_and_fast_on_a_long_judgment():
    long = JUDGMENT * 8
    t = time.perf_counter()
    runs = [best_match(QUOTE.replace("fair", "just"), long) for _ in range(3)]
    assert time.perf_counter() - t < 5
    assert len({(r.ratio, r.start, r.end) for r in runs}) == 1


def test_anchor_para_and_line_for_numbered_and_unnumbered_text():
    off = JUDGMENT.index("Some of them")
    assert anchor_of(JUDGMENT, off) == {"para": 2, "line": 2, "court": None, "heading": None, "relative": None}
    assert anchor_of("one\ntwo\nthree words here", 10) == {"para": None, "line": 3, "court": None, "heading": None, "relative": "Middle"}
    assert anchor_of("15. The rule is clear.\nIt applies.", 30)["para"] == 15


def test_tokens_keep_the_writers_spelling_and_drop_bare_punctuation():
    t = tokenize("fair, — just “and” reasonable.")
    assert [x.norm for x in t] == ["fair", "just", "and", "reasonable"] and t[0].text == "fair,"


def test_holding_snippet_finds_the_covering_passage_or_nothing():
    terms = {"person", "libert", "amplit", "articl"}
    s = holding_snippet(JUDGMENT, terms)
    assert s and "personal liberty" in s["snippet"] and s["coverage"] >= 0.5
    assert holding_snippet(JUDGMENT, {"deprec", "machin", "assess"}) is None
    hinted = holding_snippet(JUDGMENT, terms, hint="Some of them have been raised to the status of distinct fundamental rights")
    assert hinted and "distinct fundamental rights" in hinted["snippet"]


# ---------- the pipeline: grounding rides on the verdict, never decides it ----------
from src.verifier import verify_citation  # noqa: E402
from src.vetstream import verdict_dict  # noqa: E402
from tests.regression.test_quotation_accuracy import INVERTED, Model, retrieved, ssangyong  # noqa: E402

NUMBERED = ("Ssangyong vs NHAI on 8 May, 2019\n\n(1) Preliminary matters are recorded.\n\n"
            "(2) In the case of international commercial arbitrations the ground of patent illegality is not available for setting aside an award. "
            "The courts below erred in holding otherwise.\n\n" + "(3) The appeal is allowed in the terms stated and costs are left as they lie. " * 60)
EXACT = "the ground of patent illegality is not available for setting aside an award"


def test_an_exact_quote_is_verbatim_anchored_with_no_redline_and_only_the_stance_check():
    m = Model(holding_supported=False)
    v = verify_citation(ssangyong(f'The Court held "{EXACT}".'), retrieved(NUMBERED), m)
    assert v["status"] == "VERIFIED_GOOD_LAW" and v["quotation_accuracy"] == "verbatim" and m.calls == 1   # the stance check only
    assert v["diff_html"] is None and v["diff_ops"] is None and v["is_direct_quote"] is True
    assert v["source_anchor"] == {"para": 2, "line": 1, "court": "Supreme Court of India", "heading": None, "relative": None}
    assert [c["status"] for c in v["quote_checks"]] == ["verbatim"]


def test_an_altered_quote_gets_a_redline_but_stays_verified_when_the_rubric_finds_no_inversion():
    # a word that changes the rule ('not' -> 'may be'): Altered, with the redline
    altered = EXACT.replace("is not available", "may be available")
    v = verify_citation(ssangyong(f'The Court held "{altered}".'), retrieved(NUMBERED), Model(holding_supported=True))
    assert v["status"] == "VERIFIED_GOOD_LAW" and v["quotation_accuracy"] == "altered"
    assert "<ins " in v["diff_html"] and "<del " in v["diff_html"] and v["source_anchor"]["para"] == 2
    assert v["judgment_holding_snippet"] is None


def test_a_reworded_quote_that_keeps_the_rule_is_paraphrased_with_no_redline():
    # 2026-10-24: 'not' -> 'plainly never' keeps the rule; a busy reader gets the court's passage, not a strikethrough
    reworded = EXACT.replace("is not available", "is plainly never available")
    v = verify_citation(ssangyong(f'The Court held "{reworded}".'), retrieved(NUMBERED), Model(holding_supported=True))
    assert v["status"] == "VERIFIED_GOOD_LAW" and v["quotation_accuracy"] == "paraphrased"
    assert v["diff_html"] is None and v["diff_ops"] is None and v["source_anchor"]["para"] == 2 and v["judgment_holding_snippet"]


def test_an_altered_quote_the_rubric_proves_inverted_is_misquoted_with_the_redline_and_anchor():
    claim = 'The Court held "the ground of patent illegality is available for setting aside every international award".'
    v = verify_citation(ssangyong(claim), retrieved(NUMBERED), Model(holding_supported=False, quotation_accuracy="distorted", **INVERTED))
    assert v["status"] == "MISQUOTED_JUDGMENT" and v["quotation_accuracy"] == "distorted"
    assert v["diff_html"] and v["source_anchor"]["para"] == 2


def test_a_paraphrase_gets_the_courts_passage_and_an_anchor_never_a_redline():
    claim = "The Court held that patent illegality is unavailable for setting aside international commercial awards."
    v = verify_citation(ssangyong(claim), retrieved(NUMBERED), Model(holding_supported=True, supporting_quote=EXACT))
    assert v["status"] == "VERIFIED_GOOD_LAW" and v["quotation_accuracy"] == "paraphrased"
    assert v["diff_html"] is None and v["diff_ops"] is None and v["is_direct_quote"] is False
    assert "patent illegality is not available" in v["judgment_holding_snippet"] and v["source_anchor"]["para"] == 2


def test_a_bare_reference_and_a_snippet_only_judgment_carry_no_grounding():
    ref = verify_citation(ssangyong("See Ssangyong, (2019) 15 SCC 131."), retrieved(NUMBERED), Model(), test_proposition=False)
    assert ref["quotation_accuracy"] == "reference_only" and ref["source_anchor"] is None and ref["diff_html"] is None
    snippet = verify_citation(ssangyong('The Court held "the ground of patent illegality may be raised in every single proceeding".'),
                              retrieved("short snippet only"), Model(holding_supported=True))
    assert snippet["source_anchor"] is None and snippet["diff_html"] is None


def test_the_verdict_dict_carries_the_new_fields_and_a_fabricated_card_has_none():
    c = ssangyong(f'The Court held "{EXACT}".')
    d = verdict_dict(c, verify_citation(c, retrieved(NUMBERED), Model()))
    assert d["source_anchor"]["para"] == 2 and d["is_direct_quote"] and d["diff_html"] is None and "passage" not in d["quote_checks"][0]
    from src.verifier import zero_hit_result
    f = verdict_dict(c, zero_hit_result(c, "none"))
    assert f["source_anchor"] is None and f["diff_html"] is None and f["diff_ops"] is None and f["judgment_holding_snippet"] is None
    assert f["evidence"]["quotation_accuracy"] == "fabricated"


# ---------- the PDF ----------
import io  # noqa: E402

from pypdf import PdfReader  # noqa: E402

from src.report_pdf import build_pdf  # noqa: E402


def _pdf_text(verdicts):
    run = {"run_id": "r1", "score": 100, "mode": "full", "citations_total": len(verdicts), "verdicts": verdicts, "unresolved": [],
           "authorities": {"authorities": []}, "summary": {"good": len(verdicts), "unverified": 0, "misquoted": 0, "fabricated": 0, "score": 100}}
    return " ".join("\n".join(p.extract_text() for p in PdfReader(io.BytesIO(build_pdf(run))).pages).split())


def _card(**kw):
    return {"id": "c1", "verdict": "VERIFIED_GOOD_LAW", "citation": "(1978) 1 SCC 248", "case_name": "Maneka Gandhi v. Union of India", "reporter": "(1978) 1 SCC 248",
            "title": "Maneka Gandhi", "claim": "The procedure must be fair.", "actual_holding": None, "reason": "ok", "url": None, "court": "Supreme Court of India",
            "serial_no": 1, "brief_locations": [], "evidence": {"quotation_accuracy": "verbatim"}, **kw}


def test_the_pdf_shows_the_redline_the_side_by_side_and_the_verbatim_pill():
    ops = [{"op": "equal", "text": "The procedure must be"}, {"op": "del", "text": "fair, just"}, {"op": "ins", "text": "plainly <b>fair</b>"}]
    red = _pdf_text([_card(evidence={"quotation_accuracy": "altered"}, diff_ops=ops, source_anchor={"para": 3, "line": 1})])
    assert "Quote compared with the judgment | Para 3, Line 1" in red and "plainly <b>fair</b>" in red     # markup in the data is text, not layout
    assert "Red strikethrough = in the judgment, missing from your quote" in red and "Green = in your quote, not in the judgment" in red
    side = _pdf_text([_card(evidence={"quotation_accuracy": "paraphrased"}, judgment_holding_snippet="The Court said the procedure must be fair.",
                            source_anchor={"para": 3, "line": 2})])
    # 2026-10-24: one excerpt box, never a COUNSEL'S SUMMARY column that re-prints 'Claimed in brief'
    assert "COUNSEL'S SUMMARY" not in side and "EXACT EXCERPT FROM THE JUDGMENT (Para 3, Line 2)" in side and "The Court said the procedure must be fair." in side
    assert "Quote compared with the judgment" not in side
    ver = _pdf_text([_card(source_anchor={"para": 2, "line": 4})])
    assert "Verified Verbatim Match (Para 2, Line 4)" in ver and "COUNSEL'S SUMMARY" not in ver
    fab = _pdf_text([_card(verdict="FABRICATED_PRECEDENT", evidence={"quotation_accuracy": "fabricated"}, source_anchor=None, diff_ops=None)])
    assert "Quote compared" not in fab and "Verified Verbatim" not in fab


def test_a_quote_matching_nothing_is_labelled_as_the_closest_passage_only():
    c = ssangyong('The Court held "depreciation on machinery is allowed on written down value at every rate prescribed annually".')
    v = verify_citation(c, retrieved(NUMBERED), Model(holding_supported=False, quotation_accuracy="distorted", **INVERTED))
    assert v["quote_ratio"] < 0.40 and v["quote_checks"][0]["status"] == "distorted"
    ops = [{"op": "ins", "text": "invented words"}]
    text = _pdf_text([_card(evidence={"quotation_accuracy": "distorted"}, verdict="MISQUOTED_JUDGMENT", diff_ops=ops, quote_ratio=0.1,
                            source_anchor={"para": 9, "line": 2}, actual_holding="The court held otherwise.")])
    assert "Closest passage in the judgment | Para 9, Line 2" in text and "Quote compared with the judgment" not in text


# ---------- sentence snapping ----------
from src.diff_engine import anchor_label, extract_passage, snap_to_sentences  # noqa: E402

LEGAL = ("The petition was filed by Maruti Udyog Ltd. against the order of the Govt. of U.P. under Sec. 154 and Art. 21 of the Constitution. "
         "In Lalita Kumari v. Govt. of U.P. the Court examined paras. 12 and 13 of the earlier judgment in State v. Singh, Writ Petition No. 5 of 2001. "
         "The registration of the first information report is mandatory when the information discloses a cognizable offence. "
         "Thereafter the matter was adjourned.")


def test_a_snippet_starts_at_a_sentence_and_never_splits_on_a_legal_abbreviation():
    at = LEGAL.index("registration of the first")
    out = extract_passage(LEGAL, at, at + 40)
    assert out == "The registration of the first information report is mandatory when the information discloses a cognizable offence."
    inside = LEGAL.index("Lalita Kumari")
    whole = extract_passage(LEGAL, inside + 5, inside + 30)
    assert whole.startswith("In Lalita Kumari v. Govt. of U.P. the Court examined paras. 12 and 13") and whole.endswith("Writ Petition No. 5 of 2001.")
    first = extract_passage(LEGAL, LEGAL.index("Sec. 154"), LEGAL.index("Sec. 154") + 8)
    assert first.startswith("The petition was filed by Maruti Udyog Ltd. against") and first.endswith("of the Constitution.")


def test_no_clean_boundary_within_120_characters_gives_a_marked_extract():
    long = "the court considered " + "many connected submissions " * 20 + "and finally held that registration is mandatory " + "in every case " * 30
    at = long.index("registration is mandatory")
    out = extract_passage(long, at, at + 25)
    assert out.startswith("... registration is mandatory")
    assert out.endswith("...")


def test_the_top_of_a_document_and_its_end_are_clean_edges():
    assert extract_passage("Short text here.", 6, 10) == "Short text here."
    s, e, lead, trail = snap_to_sentences(LEGAL, 0, 10)
    assert (s, lead) == (0, False)


def test_snapping_is_deterministic_and_marker_free():
    t = "(7) The doctrine applies here. Another sentence follows in the text."
    at = t.index("doctrine")
    assert extract_passage(t, at, at + 8) == "The doctrine applies here." == extract_passage(t, at, at + 8)


# ---------- anchors for unnumbered judgments ----------
BODY = "x line of text here\n" * 30


def test_a_structural_heading_within_1500_characters_names_the_anchor():
    text = "Preamble\n" + BODY + "\nORDER:\nThe appeal is dismissed.\nCosts follow.\n" + BODY
    off = text.index("Costs follow")
    a = anchor_of(text, off, "Delhi High Court")
    assert a["para"] is None and a["heading"] == "ORDER" and a["relative"] is None and a["line"] == 2
    assert anchor_label(a) == "Heading: [ORDER], Line 2"
    spaced = "J U D G M E N T\nThe Court held this.\n"
    assert anchor_of(spaced, spaced.index("held"))["heading"] == "JUDGMENT"
    assert anchor_of("CONCLUSION\nThe petition fails.", 15)["heading"] == "CONCLUSION"


def test_prose_containing_a_heading_word_and_far_away_headings_are_ignored():
    prose = "The court held that the order was bad.\nIt was held so.\n" + BODY
    a = anchor_of(prose, prose.index("It was held"))
    assert a["heading"] is None and a["relative"] == "Near Beginning"
    far = "ORDER\n" + "filler words fill the line here\n" * 80 + "The finding is here."
    assert anchor_of(far, far.index("The finding"))["heading"] is None


def test_relative_position_bands_and_labels():
    text = "line\n" * 1000
    got = {frac: anchor_of(text, int(len(text) * frac))["relative"] for frac in (0.05, 0.2, 0.5, 0.75, 0.95)}
    assert got == {0.05: "Near Beginning", 0.2: "First Half", 0.5: "Middle", 0.75: "Second Half", 0.95: "Near Conclusion"}
    a = anchor_of(text, int(len(text) * 0.95))
    assert anchor_label(a) == f"Unnumbered (Near Conclusion), Line {a['line']}" and a["line"] > 900
    assert anchor_label({"para": 3, "line": 1}) == "Para 3, Line 1" and anchor_label(None) == ""


def test_numbered_paragraphs_still_win_over_headings():
    text = "ORDER\n(1) First para.\n(2) The held point is here.\n"
    a = anchor_of(text, text.index("held point"))
    assert a["para"] == 2 and a["heading"] is None


def test_the_pdf_and_api_print_the_new_locators():
    ops = [{"op": "ins", "text": "added"}]
    t1 = _pdf_text([_card(evidence={"quotation_accuracy": "altered"}, diff_ops=ops, source_anchor={"para": None, "line": 4, "heading": "ORDER", "relative": None})])
    assert "Quote compared with the judgment | Heading: [ORDER], Line 4" in t1
    t2 = _pdf_text([_card(source_anchor={"para": None, "line": 212, "heading": None, "relative": "Near Conclusion"})])
    assert "Verified Verbatim Match (Unnumbered (Near Conclusion), Line 212)" in t2
    import api
    item = api.to_item({"verdict": "VERIFIED_GOOD_LAW", "serial_no": 1, "citation": "c", "case_name": "n", "reason": "r",
                        "source_anchor": {"para": None, "line": 3, "court": None, "heading": "HELD", "relative": None}}, 1)
    assert item.source_anchor.heading == "HELD" and item.source_anchor.relative is None
