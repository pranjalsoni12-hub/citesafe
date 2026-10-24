"""Two deterministic rules the first full golden baseline (2026-10-25) caught breaking: a changed number written as a word is a change of the
rule (CS-B11), and a bare 'See' citation is never Misquoted (CS-B09)."""
import pytest

from src import verifier
from src.diff_engine import operator_change, word_diff
from src.verifier import quote_checks, verify_citation
from tests.regression.cases import BARE_CITATION_CASES, QUOTE_NUMBER_CASES
from tests.test_verifier import FakeClient, cit, ret


@pytest.mark.parametrize("case", QUOTE_NUMBER_CASES, ids=[c[0] for c in QUOTE_NUMBER_CASES])
def test_quote_numbers(case):
    _id, quote, sentence, expected = case
    full = "The appeal raises a question of procedure. " * 60 + sentence + " " + "The matter is disposed of. " * 20
    [check] = quote_checks([quote], full)
    assert check["status"] == expected
    if expected == "altered":
        assert check["diff_html"]                                                  # the redline shows the changed number


@pytest.mark.parametrize("a,b,changed", [
    ("within two weeks", "within four weeks", True),
    ("within 2 weeks", "within two weeks", False),
    ("within twenty-five days", "within 25 days", False),
    ("within thirty days", "within ninety days", True),
    ("for a month", "for one month", False),        # 'one' is left out: 'a' and 'one' are rephrasing, not a rule change
    ("for one month", "for two months", True),
    ("a fine of ten lakh rupees", "a fine of ten crore rupees", True),
])
def test_operator_change_reads_number_words(a, b, changed):
    ops, _ = word_diff(b, a)   # brief quote, judgment passage
    assert operator_change(ops) is changed


VISHAKA = ("Vishaka & Ors vs State Of Rajasthan & Ors on 13 August, 1997\n\n"
           + "Sexual harassment of working women at the workplace violates gender equality and the right to life and liberty. " * 25
           + "The guidelines and norms shall be strictly observed in all work places until suitable legislation is enacted.")


@pytest.mark.parametrize("case", BARE_CITATION_CASES, ids=[c[0] for c in BARE_CITATION_CASES])
def test_misquoted_only_for_quoted_or_attributed_text(case):
    _id, claim, expected = case
    model = FakeClient({"holding_supported": False, "confidence": 0.9, "notes": "The judgment does not concern income tax.",
                        "supporting_quote": "", "actual_holding": "", "finding": "alien_subject"})
    c = {**cit(name="Vishaka v. State of Rajasthan", reporter="(1997) 6 SCC 241", hold=claim), "year": 1997}
    r = verify_citation(c, ret(title="Vishaka & Ors vs State Of Rajasthan & Ors on 13 August, 1997", snippet=VISHAKA), model)
    assert r["status"] == expected
    if expected == "RATIO_UNCONFIRMED":
        assert (r.get("audit") or {}).get("reason") == "ABSENT" and r["judgment_holding_snippet"]


@pytest.mark.parametrize("claim,attributed", [
    ("See Vishaka v. State of Rajasthan, (1997) 6 SCC 241.", False),
    ("Expenditure is deductible. See X v. Y, (1997) 6 SCC 241.", False),
    ("In X v. Y the Court held that expenditure is deductible.", True),
    ('The Court said "expenditure is deductible".', True),
    ("In X v. Y, the Supreme Court treated such harassment as a violation of Article 21.", True),
    ("The Division Bench found that the notice was invalid.", True),
    ("The court fee was paid on the plaint.", False),            # 'court' as a noun, no court acting
])
def test_attributed_claim(claim, attributed):
    assert verifier.attributed_claim(claim) is attributed


@pytest.mark.parametrize("claim,signalled", [
    ("Expenditure is deductible. See Vishaka v. State of Rajasthan, (1997) 6 SCC 241.", True),
    ("Expenditure is deductible. See also Vishaka v. State of Rajasthan, (1997) 6 SCC 241.", True),
    ("Expenditure is deductible. Cf. Vishaka v. State of Rajasthan, (1997) 6 SCC 241.", True),
    ("Expenditure is deductible (vide Vishaka v. State of Rajasthan, (1997) 6 SCC 241).", True),
    ("Expenditure is deductible. Vishaka v. State of Rajasthan, (1997) 6 SCC 241.", False),
    ("See Vishaka v. State of Rajasthan, (1997) 6 SCC 241, where the Court held that expenditure is deductible.", False),
])
def test_signalled_only(claim, signalled):
    c = cit(name="Vishaka v. State of Rajasthan", reporter="(1997) 6 SCC 241", hold=claim)
    assert verifier.signalled_only(c) is signalled


from tests.regression.cases import PARTY_COMMA_CASES  # noqa: E402


@pytest.mark.parametrize("case", PARTY_COMMA_CASES, ids=[c[0] for c in PARTY_COMMA_CASES])
def test_a_comma_inside_an_official_party_name(case):
    from src.extractor import extract_citations
    _id, text, expected = case
    assert [c["case_name"] for c in extract_citations(text)] == [expected]
