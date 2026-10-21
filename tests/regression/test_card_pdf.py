"""Misquoted cards must show the court's real ratio; the PDF mirrors the card without any interactive text."""
import io
import json

from pypdf import PdfReader

from src.report_pdf import build_pdf
from src.types import RawCitation
from src.verifier import _PROMPT, _PROMPT_QUOTE, verify_citation


class Model:
    """Replies to the judge prompt without an actual_holding; answers the follow-up ratio prompt separately."""
    def __init__(self, ratio="The Court held that tribunals may only apply the contract terms agreed."):
        self.calls, self.prompts, self.models, self.ratio = 0, [], self, ratio

    def generate_content(self, **kw):
        self.calls += 1
        self.prompts.append(kw["contents"])
        if '{"ratio"' in kw["contents"]:
            return type("R", (), {"text": json.dumps({"ratio": self.ratio})})()
        return type("R", (), {"text": json.dumps({"holding_supported": False, "confidence": 0.9, "notes": "Contradicts the claim.",
                                                  "actual_holding": "", "finding": "inverted",
                                                  "contradicting_quote": "tribunals possess only limited power and may never rewrite the agreed contract terms"})})()


def retrieved():
    return {"found": True, "canonical_url": "https://indiankanoon.org/doc/1/", "canonical_title": "ONGC Ltd vs Saw Pipes Ltd on 17 April, 2003",
            "snippet": "The Court held that tribunals possess only limited power and may never rewrite the agreed contract terms. " * 40, "query_used": "q",
            "relaxed": False, "hit_count": 1, "docsource": "Supreme Court of India", "match_basis": "CITATION", "citation_confirmed": True}


def sawpipes():
    return RawCitation(id="c1", raw_text="(2003) 5 SCC 705", case_name="ONGC Ltd. v. Saw Pipes Ltd.", reporter="(2003) 5 SCC 705", year=2003,
                       court="Supreme Court of India", serial_no=1,
                       claimed_holding="The Supreme Court held that tribunals possess unfettered discretionary power to rewrite contract terms.")


def test_a_misquoted_result_always_carries_the_courts_real_ratio():
    m = Model()
    v = verify_citation(sawpipes(), retrieved(), m)
    assert v["status"] == "MISQUOTED_JUDGMENT" and v["actual_holding"] == m.ratio and m.calls == 2


def test_if_the_follow_up_fails_the_card_falls_back_to_the_models_finding_not_a_generic_sentence():
    m = Model(ratio="")
    v = verify_citation(sawpipes(), retrieved(), m)
    assert not v["actual_holding"] and v["discrepancy_notes"] == "Contradicts the claim."   # the UI shows `reason`


def test_prompts_ask_for_the_principle_test_not_a_macro_summary():
    for prompt in (_PROMPT, _PROMPT_QUOTE):
        assert "ANY paragraph" in prompt and "ratio decidendi or an obiter dictum" in prompt   # the principle test, in every paragraph
        assert "Never a summary of the judgment" in prompt and "Never leave this empty" not in prompt   # no macro summary of the case


def _run(verdicts):
    return {"run_id": "r1", "created_at": "2026-10-04 10:00:00", "title": "t", "citations_total": len(verdicts), "status": "completed",
            "verdicts": verdicts, "unresolved": [], "summary": {"score": 60, "good": 1, "misquoted": 1, "fabricated": 0}, "mode": "full"}


def verdict(i, kind, accuracy=None, **extra):
    return {"id": f"c{i}", "verdict": kind, "citation": f"(200{i}) 5 SCC {i}", "case_name": f"Case {i} v. State", "title": f"Case {i} v. State",
            "claim": "The Court held that x. " * 6, "reason": "Finding text.", "url": "https://indiankanoon.org/doc/1/", "court": "Supreme Court of India",
            "serial_no": i, "actual_holding": "The Court actually held the opposite rule on this point.", "evidence": {"quotation_accuracy": accuracy},
            **extra}


def pdf_text(run):
    return "\n".join(p.extract_text() for p in PdfReader(io.BytesIO(build_pdf(run))).pages)


def test_pdf_shows_the_ratio_label_and_the_quotation_accuracy_pill_only_when_there_is_one():
    text = pdf_text(_run([verdict(1, "VERIFIED_GOOD_LAW", "paraphrased"), verdict(2, "MISQUOTED_JUDGMENT", "distorted"),
                          verdict(3, "VERIFIED_GOOD_LAW", "verbatim"), verdict(4, "VERIFIED_GOOD_LAW", None)]))
    assert "COURT RATIO / HOLDING" in text and "CLAIMED IN BRIEF" in text and "ACTUAL JUDICIAL HOLDING" not in text
    assert "Quotation Accuracy: Paraphrased" in text and "Quotation Accuracy: Distorted" in text and "Quotation Accuracy: Verbatim" in text
    assert text.count("Quotation Accuracy:") == 3                     # the null one renders nothing


def test_no_interactive_text_ever_enters_the_pdf():
    text = pdf_text(_run([verdict(1, "MISQUOTED_JUDGMENT", "distorted"), verdict(2, "FABRICATED_PRECEDENT")])).lower()
    for ui in ("check and verify again", "recheck", "verify again", "show more", "close"):
        assert ui not in text, ui


def test_a_misquoted_block_is_never_split_across_pages():
    verdicts = [verdict(i, "MISQUOTED_JUDGMENT" if i % 2 else "VERIFIED_GOOD_LAW", "distorted" if i % 2 else "paraphrased") for i in range(1, 41)]
    pages = [p.extract_text() for p in PdfReader(io.BytesIO(build_pdf(_run(verdicts)))).pages]
    for p in pages:   # a comparison table's two labels always sit on the same page as its content
        assert p.count("CLAIMED IN BRIEF") == p.count("COURT RATIO / HOLDING")
        assert p.count("COURT RATIO / HOLDING") == p.count("The Court actually held the opposite rule on this point.")


def test_misquoted_card_is_linear_claim_then_ratio_then_redline_callout_with_legend():
    ops = [{"op": "equal", "text": "tribunals possess"}, {"op": "del", "text": "limited"}, {"op": "ins", "text": "unfettered"}, {"op": "equal", "text": "power"}]
    v = {**verdict(1, "MISQUOTED_JUDGMENT", "distorted"), "diff_ops": ops, "quote_ratio": 0.6, "source_anchor": {"para": 12, "line": 3}}
    text = pdf_text(_run([v]))
    claim, ratio, callout, legend = (text.index(x) for x in ("CLAIMED IN BRIEF", "COURT RATIO / HOLDING", "Quote compared with the judgment", "= in the judgment, missing from your quote"))
    assert claim < ratio < callout < legend
    assert "COURT RATIO / HOLDING (PARA 12, LINE 3)" in text
