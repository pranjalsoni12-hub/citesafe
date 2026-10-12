"""The court's rule is recognised by broad families of judicial signalling patterns, not by a fixed phrase list: any phrasing that formulates,
affirms or applies a rule counts, and bare facts and mechanical decrees do not."""
import pytest

from src.retrieval import (bm25_rank, build_context, closest_passage, corroborated, is_decree, paragraphs, principle_signals, query_terms)

# each family, with phrasings that are NOT the spec's own examples
BENCH = ["We are firmly of the opinion that an arbitrator cannot award interest for the pre-reference period without a contractual bar.",
         "In our humble view the doctrine of frustration does not extend to a mere rise in cost.",
         "We have not the slightest hesitation in holding that the clause is void.",
         "The only conclusion possible is inescapable: the agreement was vitiated.",
         "We hold and declare that the notification is ultra vires."]
SETTLED = ["It is well-entrenched that a court cannot rewrite the bargain between the parties.",
           "The proposition has been long settled by a catena of decisions.",
           "The question is no longer res integra.",
           "A conspectus of the authorities shows that interest follows the principal.",
           "The legal position that emerges from these precedents is that limitation runs from denial of the claim.",
           "Broadly stated, the principles governing the grant of injunction are as follows."]
FRAMING = ["The questions that arise for our consideration are two.",
           "Our answer to Question No. 2 is in the negative.",
           "The guidelines laid down are: (i) notice must be given; (ii) a hearing must follow."]
SUBMISSION = ["We are unable to accept the contention that the State cannot be made liable under Section 70.",
              "The submission that the clause operates as an absolute bar cannot be countenanced.",
              "The High Court fell into error in holding that the suit was barred."]
STATUTE = ["Section 70 of the Indian Contract Act, 1872 is not confined to cases of contract and operates where a benefit is accepted.",
           "The scope of Section 34 of the Arbitration and Conciliation Act is limited to the grounds enumerated."]
FACTS = ["The appellant was appointed on 12 March 1998 as a clerk in the department.",
         "Pursuant to the notice, the respondent filed a reply on 4 May 2001 and the matter was listed before the Tribunal.",
         "Heard learned counsel for the parties."]
DECREES = ["The appeal is dismissed.", "Ordered accordingly.", "The impugned judgment is upheld. No order as to costs.", "Appeals are allowed and disposed of."]


@pytest.mark.parametrize("text", BENCH + SETTLED + FRAMING + SUBMISSION + STATUTE)
def test_rule_formulating_phrasings_are_recognised_in_many_wordings(text):
    assert principle_signals(text), text


@pytest.mark.parametrize("text", FACTS + DECREES)
def test_facts_and_mechanical_decrees_carry_no_signal(text):
    assert not principle_signals(text), text


def test_the_families_are_named_and_distinct():
    assert principle_signals(BENCH[0]) == ["bench_opinion"] or "bench_opinion" in principle_signals(BENCH[0])
    assert "settled_law" in principle_signals(SETTLED[2]) and "submission" in principle_signals(SUBMISSION[1])
    assert "statutory" in principle_signals(STATUTE[0])


@pytest.mark.parametrize("text", DECREES)
def test_one_line_decrees_are_recognised(text):
    assert is_decree(text)


def test_a_long_analytical_paragraph_that_ends_with_dismissed_is_not_a_decree():
    assert not is_decree(("We are of the view that Section 70 applies to a benefit accepted without a contract and the State is liable. " * 4) + "The appeal is dismissed.")


def _judgment(rule, rule_at=300, n=600):
    paras = [f"({i}) The appellant filed an application in the matter number {i} before the registry; the hearing was adjourned several times." for i in range(1, n + 1)]
    paras[rule_at] = rule
    paras[-1] = "The appeal is dismissed."
    return "\n".join(paras)


def test_the_rule_paragraph_outranks_recitation_that_repeats_the_same_words_and_the_decree_never_ranks():
    claim = "Section 70 of the Indian Contract Act makes the State liable for a benefit it accepts."
    rule = "(301) We hold that Section 70 of the Indian Contract Act applies and the State is liable for the benefit it accepted."
    noise = "(302) Counsel mentioned Section 70 of the Indian Contract Act in passing and the State was represented by an advocate."
    paras = paragraphs(_judgment(rule).replace("(303)", "(303)") + "\n" + noise)
    ranked = bm25_rank(paras, query_terms(claim))
    assert paras[ranked[0][2]].text == rule
    assert all(not is_decree(paras[i].text) for _, _, i in ranked)


def test_a_rule_endorsed_in_a_dismissed_appeal_still_corroborates_the_claim():
    claim = "A limitation period runs from the denial of the claim, not from completion of the work."
    rule = ("(88) We are of the considered view that, in a running account contract, the limitation period begins to run from the denial of the "
            "claim and not from the completion of the work, and the High Court fell into error in holding otherwise.")
    text = _judgment(rule, rule_at=88, n=300)
    assert len(text) > 15_000 and corroborated(text, claim, 15_000)


def test_with_no_confident_paragraph_the_closest_passage_is_still_offered():
    claim = "Quantum meruit applies to a void agreement under Section 70."
    text = _judgment("(301) The court discussed the agreement and the work performed under it at some length.")
    found = closest_passage(text, claim)
    assert found and "agreement" in found["snippet"] and found["anchor"] and not build_context(text, claim, threshold=15_000).corroborated
    assert closest_passage("nothing relevant at all here", "zebra giraffe") is None


# ---------- safeguards: no positional hard-drop, unboosted fallback ----------

from src.retrieval import is_factual_narrative  # noqa: E402


def test_only_explicit_factual_narrative_opening_paragraphs_are_skipped_not_whatever_sits_first():
    assert is_factual_narrative("The appellant was appointed as a clerk on 12 March 1998 and the respondent filed a reply on 4 May 2001.")
    assert is_factual_narrative("Heard learned counsel for the parties. The brief facts are as follows.")
    assert not is_factual_narrative("(2) Interest on delayed payment is payable from the date the amount fell due, whatever the contract says.")


def test_an_upfront_holding_without_signal_words_is_still_found():
    claim = "Interest on delayed payment is payable from the date the amount fell due."
    holding = "(2) Interest on delayed payment is payable from the date the amount fell due, whatever the contract says."
    filler = [f"({i}) The registry listed matter number {i} for hearing on a later date in the usual course." for i in range(3, 500)]
    text = "\n".join([holding] + filler)                   # the very first paragraph, the first 15% of the judgment
    assert len(text) > 15_000
    ctx = build_context(text, claim, threshold=15_000)
    assert holding in ctx.text and ctx.corroborated


def test_an_opening_fact_paragraph_that_repeats_the_claim_words_is_skipped_in_favour_of_the_analysis():
    claim = "Interest on delayed payment is payable from the date the amount fell due."
    facts = "(1) The appellant was appointed on 12 March 1998; the respondent filed a reply on 4 May 2001 claiming interest on delayed payment from the date the amount fell due."
    rule = "(250) We are of the view that interest on delayed payment is payable from the date the amount fell due."
    paras = [facts] + [f"({i}) The registry listed matter number {i} for hearing on a later date in the usual course." for i in range(2, 250)] + [rule]
    ranked = bm25_rank(paragraphs("\n".join(paras)), query_terms(claim))
    assert paragraphs("\n".join(paras))[ranked[0][2]].text == rule
    assert 0 not in [i for _, _, i in ranked]


def test_when_the_boosted_pool_is_not_confident_the_unboosted_top_paragraphs_are_used():
    """A signalling paragraph that shares one term with the claim must not hide the plain paragraph that really carries it."""
    claim = "Limitation for a suit on a running account begins when the final bill is denied."
    plain = "(120) In a running account the limitation for the suit begins only when the final bill is denied by the employer."
    decoy = "(121) We are of the view that limitation is a mixed question and the High Court fell into error in holding otherwise on facts."
    filler = [f"({i}) The registry listed matter number {i} for hearing on a later date in the usual course." for i in range(1, 400) if i not in (120, 121)]
    text = "\n".join(filler[:119] + [plain, decoy] + filler[119:])
    ctx = build_context(text, claim, threshold=15_000)
    assert ctx.corroborated and plain in ctx.text
    assert corroborated(text, claim, 15_000)
