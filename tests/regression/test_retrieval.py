"""Threshold-branched, in-memory targeted retrieval: a short judgment is passed whole, a long one is reduced to the paragraphs that carry the
claim (BM25 + co-occurrence, n-gram index for quotes), with structural anchors when nothing is confident. Regression: a landmark judgment of
about a million characters was demoted because the model only ever saw a fixed 8,000-character mix of it."""
import json

from src.retrieval import CONFIDENT, bm25_rank, build_context, corroborated, paragraphs, provisions, query_terms, structural_anchors
from src.types import RawCitation
from src.verifier import CHAR_THRESHOLD, verify_citation

CLAIM = "Reservation under Article 16(4) must not exceed fifty per cent and the creamy layer is excluded."
RULE = ("(742) We hold that the reservations contemplated in Article 16(4) should not exceed fifty per cent, and that the creamy layer among "
        "the backward classes must be excluded from the benefit of the reservation.")


def _filler(n, tag="procedure"):
    topics = ["the notice was served on the respondent", "the appeal was admitted after condoning delay", "the affidavit of the deponent was filed",
              "the counsel for the petitioner relied on the earlier order", "costs shall follow the event in the usual manner",
              "the record of the lower court was called for and perused", "the interim order was continued until further hearing"]
    return [f"({i}) In the matter of {tag} number {i}, {topics[i % len(topics)]}; the registry noted the dates of hearing." for i in range(1, n + 1)]


def _long(buried=RULE, n=2200, at=1100):
    paras = _filler(n)
    if buried:
        paras[at] = buried
    return "\n".join(paras)


def test_a_judgment_up_to_the_threshold_is_passed_whole_and_untouched():
    assert CHAR_THRESHOLD == 15_000
    for size in (900, 14_900, 15_000):
        text = ("The court examined the record carefully. " * 400)[:size]
        ctx = build_context(text, CLAIM, threshold=CHAR_THRESHOLD)
        assert ctx.mode == "full" and ctx.text == text.strip()      # no slicing, no markers


def test_one_character_over_the_threshold_triggers_targeted_retrieval():
    body = "\n".join(_filler(200))[:15_001]
    ctx = build_context(body, CLAIM, threshold=CHAR_THRESHOLD)
    assert len(body) > CHAR_THRESHOLD and ctx.mode in ("lexical", "structural") and len(ctx.text) < len(body)


def test_bm25_finds_the_buried_paragraph_in_a_huge_judgment():
    text = _long()
    assert len(text) > 250_000
    paras = paragraphs(text)
    ranked = bm25_rank(paras, query_terms(CLAIM))
    assert paras[ranked[0][2]].text == RULE and ranked[0][1] >= CONFIDENT


def test_the_window_is_small_ordered_and_carries_the_rule_with_neighbouring_context():
    ctx = build_context(_long(), CLAIM, threshold=CHAR_THRESHOLD)
    assert ctx.mode == "lexical" and ctx.corroborated and RULE in ctx.text
    assert len(ctx.text.split()) <= 1_200 and len(ctx.text) < 5_000
    assert "registry noted the dates of hearing" in ctx.text      # the sentence before / after the paragraph is included
    assert build_context(_long(), CLAIM, threshold=CHAR_THRESHOLD).text == ctx.text   # deterministic


def test_the_window_never_exceeds_the_word_cap(monkeypatch):
    monkeypatch.setenv("CITESAFE_WINDOW_WORDS", "250")
    paras = _filler(2000)
    for k in (300, 900, 1500):
        paras[k] = RULE.replace("(742)", f"({k})") + " " + "The court elaborated the point at length. " * 20
    ctx = build_context("\n".join(paras), CLAIM, threshold=CHAR_THRESHOLD)
    assert len(ctx.text.split()) <= 250


def test_statutory_provisions_are_single_spelling_insensitive_tokens():
    assert provisions("Article 16(4) and Section 154 and Art. 21") == ["art16_4", "sec154", "art21"]
    assert provisions("see Sec. 154(1)") == ["sec154_1"]
    assert "art16_4" in query_terms(CLAIM)


def test_a_direct_quote_isolates_its_paragraph_not_a_decoy():
    quote = "should not exceed fifty per cent, and that the creamy layer among the backward classes must be excluded"
    paras = _filler(2200)
    paras[400] = "The creamy layer, the fifty per cent ceiling and the backward classes were all discussed generally by counsel at the bar."
    paras[1500] = RULE
    ctx = build_context("\n".join(paras), "The Court held that " + quote, [quote], threshold=CHAR_THRESHOLD)
    assert ctx.mode == "quote" and RULE in ctx.text and "discussed generally by counsel" not in ctx.text


def test_with_no_confident_paragraph_the_conclusion_and_the_headnote_are_used():
    paras = _filler(2200)
    paras.insert(3, "HEADNOTE")
    paras.insert(4, "Reservation: the ceiling and the exclusion of the creamy layer are the subject of this decision under Article 16(4).")
    paras[-4:] = ["(2197) The appeals are disposed of accordingly.", "(2198) The operative order is as follows.", "(2199) Costs as per the earlier order.",
                  "(2200) The petition is allowed in part and the matter is remitted."]
    ctx = build_context("\n".join(paras), "Quantum meruit applies to a void agreement under Section 70 of the Contract Act.", threshold=CHAR_THRESHOLD)
    assert ctx.mode == "structural" and set(ctx.anchors_used) == {"headnote", "conclusion"} and not ctx.corroborated
    assert "The petition is allowed in part" in ctx.text and "HEADNOTE" in ctx.text
    conclusion = dict(structural_anchors(paragraphs("\n".join(paras))))["conclusion"]
    assert 10 <= len(paragraphs(conclusion)) <= 15


def test_structural_anchors_without_a_headnote():
    anchors = structural_anchors(paragraphs("\n".join(_filler(60))))
    assert [n for n, _ in anchors] == ["conclusion"]


def test_a_headnote_that_covers_the_claim_corroborates_it():
    paras = _filler(2200)
    paras.insert(2, "SYLLABUS")
    paras.insert(3, "Held: reservations under Article 16(4) cannot exceed fifty per cent; the creamy layer is excluded.")
    assert corroborated("\n".join(paras), CLAIM, threshold=CHAR_THRESHOLD)
    assert not corroborated("\n".join(_filler(2200)), CLAIM, threshold=CHAR_THRESHOLD)


# ---------- through the verifier ----------

class Model:
    """Says 'supports' only when its prompt really contains the rule; otherwise the honest 'not addressed'."""
    def __init__(self):
        self.models, self.prompts = self, []

    def generate_content(self, **kw):
        self.prompts.append(kw["contents"])
        seen = "We hold that the reservations contemplated" in kw["contents"]   # the claim itself is in the prompt too: look for the court's own words
        j = {"holding_supported": seen, "confidence": 0.9, "notes": "n", "actual_holding": "Reservations are capped at fifty per cent.",
             "finding": "paraphrase" if seen else "not_addressed", "supporting_quote": ""}
        return type("R", (), {"text": json.dumps(j)})()


def _cit():
    return RawCitation(id="c1", raw_text="AIR 1993 SC 477", case_name="Indra Sawhney v. Union of India", reporter="AIR 1993 SC 477", year=1993,
                       court="Supreme Court of India", claimed_holding=CLAIM, serial_no=1)


def _ret(text):
    return {"found": True, "canonical_url": "https://indiankanoon.org/doc/1/", "canonical_title": "Indra Sawhney Etc. Etc vs Union Of India on 16 November, 1992",
            "snippet": text, "query_used": "q", "relaxed": False, "hit_count": 1, "docsource": "Supreme Court of India", "match_basis": "CITATION",
            "citation_confirmed": True}


def test_a_landmark_judgment_is_verified_because_the_model_now_sees_the_right_paragraph():
    m = Model()
    v = verify_citation(_cit(), _ret(_long()), m)
    assert v["status"] == "VERIFIED_GOOD_LAW" and RULE in m.prompts[0] and len(m.prompts[0]) < 12_000


def test_ratio_unconfirmed_needs_the_judgment_to_have_no_corroborating_text():
    m = Model()
    v = verify_citation(_cit(), _ret(_long(buried=None)), m)
    assert v["status"] == "RATIO_UNCONFIRMED" and v["quotation_accuracy"] == "unconfirmed"


def test_a_not_addressed_answer_is_overruled_when_the_judgment_corroborates_the_claim():
    class Pedantic(Model):
        def generate_content(self, **kw):
            j = {"holding_supported": False, "confidence": 0.9, "notes": "n", "actual_holding": "x", "finding": "not_addressed", "supporting_quote": ""}
            return type("R", (), {"text": json.dumps(j)})()
    v = verify_citation(_cit(), _ret(_long()), Pedantic())
    assert v["status"] == "VERIFIED_GOOD_LAW"
    # the pipeline located the adopting paragraph itself: the card cites it and never adds 'the exact point was not located' (QA 2026-10-21)
    assert v["audit"]["reason"] in ("ADOPTED", "CORROBORATED") and ("pinpoint" in v["discrepancy_notes"]) == (v["audit"]["reason"] == "CORROBORATED")


def test_a_short_judgment_reaches_the_model_whole():
    text = "The Court considered the matter. " * 300 + RULE + " The appeal is dismissed. " * 30
    assert 8_000 < len(text) <= CHAR_THRESHOLD
    m = Model()
    verify_citation(_cit(), _ret(text), m)
    assert text.strip() in m.prompts[0]
