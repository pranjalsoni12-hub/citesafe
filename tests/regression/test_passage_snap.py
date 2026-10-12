"""Passages snap outward to whole sentences (or the clause / paragraph edge), never to an arbitrary character slice: a snippet longer than the limit
used to be cut at 480 characters mid-clause ('... the supplementary agreement, which was executed under econ ...')."""
import pytest

from src.diff_engine import extract_passage, sentence_spans
from src.retrieval import closest_passage

S1 = "The supplementary agreement was executed under economic compulsion and so it cannot bind the contractor after the work was completed."
S2 = "The Court therefore held that Larsen & Toubro Ltd. v. Puri Construction (P) Ltd. does not permit such an agreement to stand."
S3 = "Counsel for the respondent argued otherwise; that argument fails for the reasons given earlier in this judgment."


def _long(n=6):
    return " ".join([S1, S2, S3] * n)


def test_a_long_passage_ends_on_a_complete_sentence_not_mid_clause():
    text = _long()
    out = extract_passage(text, 0, len(text), limit=480)
    assert len(out) <= 484 and out.endswith((".", "!", "?")) and not out.endswith("...")
    assert not out.endswith(("econ", "Ltd", "v"))


def test_abbreviations_inside_the_passage_are_not_sentence_ends():
    out = extract_passage(_long(), 0, 10, limit=300)
    assert "Larsen & Toubro Ltd. v. Puri Construction (P) Ltd." in out or not out.rstrip(".").endswith(("Ltd", "v", "Toubro Ltd"))


def test_a_single_overlong_sentence_is_cut_at_a_clause_not_a_word_and_flagged():
    sentence = ("The agreement, which was executed under pressure; and which the contractor signed only to receive payment; " * 8).strip()
    text = sentence + " Then another sentence follows."
    out = extract_passage(text, 0, len(text), limit=300)
    assert out.endswith("...") and out.rstrip(". ").endswith((";", ",")) and len(out) <= 306


def test_a_passage_within_the_limit_is_unchanged_in_substance():
    text = S1 + " " + S2
    assert extract_passage(text, 0, len(text), limit=480) == text


def test_sentence_spans_respect_abbreviations_and_initials():
    text = "Lalita Kumari v. Govt. of U.P. was decided in 2013. The Court held that registration is mandatory. Costs follow."
    spans = [text[a:b] for a, b in sentence_spans(text)]
    assert spans == ["Lalita Kumari v. Govt. of U.P. was decided in 2013.", "The Court held that registration is mandatory.", "Costs follow."]


def test_closest_passage_is_whole_sentences_chosen_for_the_claim_not_the_paragraph_opening():
    opening = ("The appellant was a contractor engaged by the department in 1998 for road works across three districts and was paid in instalments over "
               "several years. ") * 3
    rule = "A supplementary agreement extracted from a dependent contractor under economic compulsion is vitiated and cannot bind him."
    tail = "The appeal is accordingly dismissed on the facts of this case and the parties shall bear their own costs in the matter as ordered."
    para = f"(7) {opening}{rule} {tail}"
    text = "\n".join([f"({i}) The registry listed matter number {i} for hearing on a later date in the usual course." for i in range(1, 300)][:6] + [para]
                     + [f"({i}) The registry listed matter number {i} for hearing on a later date in the usual course." for i in range(8, 300)])
    found = closest_passage(text, "A supplementary agreement signed under economic compulsion by a contractor is vitiated.")
    assert found and "supplementary agreement" in found["snippet"] and found["snippet"].rstrip().endswith((".", "!", "?"))
    assert found["snippet"].count("The appellant was a contractor engaged") <= 1       # narrowed to the claim's sentence and its neighbours, not the whole paragraph
    assert found["snippet"][0].isupper()                                              # opens on a sentence start
    assert len(found["snippet"]) <= 490
