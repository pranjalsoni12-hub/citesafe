"""Tier 3 'Ratio Unconfirmed': a real citation whose asserted proposition was not located is amber, half credit, and says so everywhere."""
import io

from pypdf import PdfReader

from api import PRIMARY_VERDICTS, QUOTE_STATUSES, to_item
from src.report_pdf import ACCURACY, VERDICT, _amber_callout, _typo_corrected, build_pdf
from src.runs import summarize
from src.verifier import RATIO_UNCONFIRMED_NOTE
from tests.regression.test_card_pdf import _run, verdict

PILL = "Citation Exists · Holding Unverified"


def _unconfirmed(i=1, **extra):
    return verdict(i, "RATIO_UNCONFIRMED", "unconfirmed", reason=RATIO_UNCONFIRMED_NOTE, **extra)


def _text(run):
    return "\n".join(p.extract_text() for p in PdfReader(io.BytesIO(build_pdf(run))).pages)


def test_the_status_is_amber_in_the_pdf_palette():
    label, fg, bg = VERDICT["RATIO_UNCONFIRMED"]
    assert label == "Ratio Unconfirmed" and fg.hexval().lower() == "0xd97706" and bg.hexval().lower() == "0xfffbeb"
    assert ACCURACY["unconfirmed"][0] == PILL


def test_the_pdf_shows_the_status_in_chips_toa_legend_and_card_with_the_notice():
    text = " ".join(_text(_run([_unconfirmed(1), verdict(2, "VERIFIED_GOOD_LAW", "paraphrased")])).split())
    assert text.count("Ratio Unconfirmed") >= 4                       # chip, table of authorities, card header / callout, legend
    assert PILL in text and " ".join(RATIO_UNCONFIRMED_NOTE.split()) in text
    assert "Court Held" not in text.split("Case 1 v. State")[1].split("Case 2 v. State")[0]   # nothing is claimed as held for it


def test_no_ratio_chip_when_there_is_none():
    header = " ".join(_text(_run([verdict(1, "VERIFIED_GOOD_LAW", "paraphrased")])).split()).split("Total citations checked")[0]
    assert "Ratio Unconfirmed" not in header


def test_typo_corrected_marker_only_for_a_corrected_authority_and_an_amber_callout():
    corrected = {"kind": "corrected", "original_citation": "56 (1997) DLT 166", "locations": [], "verified_citation": "65 (1997) DLT 166", "court": "Delhi High Court"}
    v = verdict(1, "VERIFIED_GOOD_LAW", "paraphrased", discrepancy=corrected, original_citation="56 (1997) DLT 166")
    assert _typo_corrected(v) and not _typo_corrected(verdict(2, "VERIFIED_GOOD_LAW", "paraphrased"))
    text = " ".join(_text(_run([v, verdict(2, "VERIFIED_GOOD_LAW", "paraphrased")])).split())
    assert text.count("[Typo Corrected]") == 2 and "Citation Corrected During Audit" in text    # header pill + table of authorities row
    t = _amber_callout([])
    assert any(c[0] == "BACKGROUND" and c[3].hexval().lower() == "0xfffbeb" for c in t._bkgrndcmds)
    assert any(c[0] == "BOX" and c[4].hexval().lower() == "0xd97706" for c in t._linecmds) and any(c[0] == "LINEBEFORE" for c in t._linecmds)


def test_api_names_the_status_and_the_pill():
    assert PRIMARY_VERDICTS["RATIO_UNCONFIRMED"] == "Ratio Unconfirmed" and QUOTE_STATUSES["unconfirmed"] == PILL
    item = to_item({**_unconfirmed(), "evidence": {"quotation_accuracy": "unconfirmed"}}, 1)
    assert item.primary_verdict == "Ratio Unconfirmed" and item.quotation_accuracy == PILL and item.source_anchor is None


def test_summary_counts_and_scores_it_at_half_credit():
    s = summarize([{"verdict": "VERIFIED_GOOD_LAW"}, {"verdict": "RATIO_UNCONFIRMED"}, {"verdict": "FABRICATED_PRECEDENT"}])
    assert s["ratio_unconfirmed"] == 1 and s["score"] == 50 and s["good"] == 1 and s["pending"] == 0


# ---------- two badges, closest passage and commentary in the PDF ----------

from src.taxonomy import attach  # noqa: E402


def _with_analysis(v):
    return attach(v)


def test_the_card_header_shows_both_badges_and_the_legend_explains_them():
    v = _with_analysis(verdict(1, "MISQUOTED_JUDGMENT", "distorted"))
    text = " ".join(_text(_run([v, _with_analysis(verdict(2, "VERIFIED_GOOD_LAW", "paraphrased"))])).split())
    assert "Citation Verified" in text and "Contrary Ruling by Court" in text and "Legal Principle Matches" in text
    assert "Part 3: The Two Badges on Each Card" in text and "Principle Not Found in Judgment" in text


def test_a_ratio_unconfirmed_card_shows_the_closest_passage_and_why_it_falls_short():
    v = _with_analysis(_unconfirmed(1, judgment_holding_snippet="The court discussed limitation only.", source_anchor={"para": 14, "line": 2}))
    text = " ".join(_text(_run([v])).split())
    assert "Closest passage in the judgment" in text and "The court discussed limitation only." in text and "Para 14, Line 2" in text
    assert "VERIFICATION AUDIT" in text and "does not state or apply the specific principle asserted in the brief" in text


def test_commentary_links_are_listed_under_the_card_when_they_were_fetched():
    v = _with_analysis(verdict(1, "VERIFIED_GOOD_LAW", "paraphrased"))
    v["analysis"]["external_resources"]["commentary_and_analysis"] = [
        {"rank": 1, "source_name": "LiveLaw", "title": "Boghara Polyfab explained", "url": "https://www.livelaw.in/a1", "relevance_type": "DEDICATED_CASE_ANALYSIS", "badge_label": "Case Analysis"}]
    text = " ".join(_text(_run([v])).split())
    assert "Practice Notes & Articles (1)" in text and "[Case Analysis]" in text and "Boghara Polyfab explained" in text and "\u00b7 livelaw.in" in text
    assert "Practice Notes & Articles" not in " ".join(_text(_run([_with_analysis(verdict(2, "VERIFIED_GOOD_LAW", "paraphrased"))])).split())


def test_a_card_saved_before_the_taxonomy_still_renders():
    assert "Verified Good Law" in " ".join(_text(_run([verdict(1, "VERIFIED_GOOD_LAW", "paraphrased")])).split())


def test_commentary_tags_always_close_their_brackets_and_read_label_title_domain():
    links = [{"rank": i, "source_name": n, "title": "A very long commentary title about arbitration and economic duress " * 2, "url": f"https://www.{d}/p{i}",
              "relevance_type": "x", "badge_label": b} for i, (n, d, b) in enumerate(
                  [("LiveLaw", "livelaw.in", "Case Analysis"), ("SCC Online", "scconline.com", "Doctrinal Analysis"), ("Mondaq", "mondaq.com", "Practice Note")], 1)]
    v = _with_analysis(verdict(1, "VERIFIED_GOOD_LAW", "paraphrased"))
    v["analysis"]["external_resources"]["commentary_and_analysis"] = links
    text = " ".join(_text(_run([v])).split())
    for label, domain in (("Case Analysis", "livelaw.in"), ("Doctrinal Analysis", "scconline.com"), ("Practice Note", "mondaq.com")):
        assert f"[{label}]" in text and f"· {domain}" in text
    commentary = text.split("Practice Notes & Articles")[1]
    assert commentary.count("[") == commentary.count("]") == 3
