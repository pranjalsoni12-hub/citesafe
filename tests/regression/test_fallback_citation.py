"""Regression: a fabricated citation attached to a REAL case name ('Maneka Gandhi v. Union of India, (1985) 9 SCC 999') was sometimes called a
Semi-Verified Record because a web page about the real case happened to contain the year 1985. When the brief gives a structured citation, the
citation itself (volume + reporter + page, or a neutral citation) must appear in the lead; the year alone never rescues it."""
import pytest

from src.fallback import relevant, resolve
from src.retriever import citation_variants

CASE = "Maneka Gandhi v. Union of India"
FAKE = "(1985) 9 SCC 999"


def page(title, body="", url="https://www.livelaw.in/x"):
    return {"title": title, "body": body, "href": url}


def _rel(result, reporter=FAKE, year=1985):
    return relevant(result, CASE, citation_variants(reporter), year)


def test_a_page_about_the_real_case_that_only_mentions_the_year_is_not_a_lead_for_a_structured_citation():
    p = page("Maneka Gandhi v. Union of India: personal liberty explained", "The Supreme Court decided the case in 1978; a 1985 article revisited it.")
    assert _rel(p) is False


@pytest.mark.parametrize("body", [
    "Maneka Gandhi v. Union of India, (1985) 9 SCC 999 was cited.",
    "(1985) 9 S.C.C. 999",
    "1985 (9) SCC 999",
])
def test_the_citation_itself_in_any_spacing_still_makes_a_page_a_lead(body):
    assert _rel(page("Maneka Gandhi v. Union of India", body)) is True


def test_a_neutral_or_vendor_citation_must_also_appear_itself():
    reporter = "2024 SCC OnLine Del 4471"
    assert relevant(page("Orion Steels v. Union of India", "decided in 2024"), "Orion Steels v. Union of India", citation_variants(reporter), 2024) is False
    assert relevant(page("Orion Steels v. Union of India", "2024 SCC OnLine Del 4471 held"), "Orion Steels v. Union of India", citation_variants(reporter), 2024) is True


def test_with_no_checkable_citation_the_year_may_still_support_a_page():
    assert relevant(page("Maneka Gandhi v. Union of India", "in 1985"), CASE, citation_variants("Writ Petition No. 12 of 1985"), 1985) is True


def test_resolve_does_not_turn_a_year_mention_into_a_semi_verified_record():
    web = lambda q: [page("Maneka Gandhi v. Union of India | LiveLaw", "A 1985 retrospective on the passport case.")]   # noqa: E731
    assert resolve(CASE, FAKE, 1985, web, lambda q: []) is None


def test_resolve_still_returns_a_lead_when_the_page_prints_the_citation():
    web = lambda q: [page("Maneka Gandhi v. Union of India | LiveLaw", "Maneka Gandhi v. Union of India, (1985) 9 SCC 999")]   # noqa: E731
    kind, info = resolve(CASE, FAKE, 1985, web, lambda q: [])
    assert kind == "unverified"


def test_the_same_volume_and_page_with_another_year_is_a_different_citation():
    """A fabricated '(2009) 3 SCC 49' beside a real case whose page prints '(2015) 3 SCC 49' must not be rescued by the shared volume and page."""
    case, fake = "Associate Builders v. Delhi Development Authority", "(2009) 3 SCC 49"
    real_page = page("Associate Builders v. Delhi Development Authority", "Associate Builders v. DDA, (2015) 3 SCC 49; the 2009 amendment was discussed.")
    assert relevant(real_page, case, citation_variants(fake), 2009) is False
    assert relevant(real_page, case, citation_variants("(2015) 3 SCC 49"), 2015) is True
    web = lambda q: [real_page]   # noqa: E731
    assert resolve(case, fake, 2009, web, lambda q: []) is None
