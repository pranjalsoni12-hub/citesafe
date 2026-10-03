"""The evidence classifier and the outcome truth table."""
import itertools

import pytest

from src import evidence as ev

CASES = [  # cited court, reporter, found forum, plausible?
    ("Delhi High Court", "(2011) 332 ITR 167 (Del)", "Income Tax Appellate Tribunal - Delhi", False),   # tribunal vs court
    ("Delhi High Court", "(2011) 332 ITR 167 (Del)", "Delhi High Court", True),
    ("Delhi High Court", "(2011) 332 ITR 167 (Del)", "Bombay High Court", False),                       # wrong High Court
    (None, "(2011) 332 ITR 167 (Bom)", "Delhi High Court", False),                                       # code only
    ("Supreme Court", "(2015) 3 SCC 49", "Delhi High Court", False),                                     # lower court, same parties
    ("Supreme Court", "(2015) 3 SCC 49", "Supreme Court of India", True),
    ("Delhi High Court", "2022 SCC OnLine Del 1", "Supreme Court of India", False),
    ("NCLAT", "(2020) SCC OnLine NCLAT 100", "National Company Law Appellate Tribunal", True),            # tribunal cited
    ("Supreme Court", "(2015) 3 SCC 49", "Customs, Excise and Gold Tribunal - Delhi", False),
    (None, "(2011) 332 ITR 167", None, True),                                                            # unknown forum: no objection
]


@pytest.mark.parametrize("court,reporter,found,expected", CASES)
def test_forum_plausibility(court, reporter, found, expected):
    assert ev.forum_plausible(court, reporter, found) is expected


def test_party_names_containing_commission_or_board_are_not_tribunals():
    assert ev.forum_kind("Delhi High Court") == "HC" and ev.forum_kind("Commissioner Of Income Tax") == ""


def test_outcome_truth_table_is_exhaustive():
    for web_ran, kind, structural in itertools.product((True, False), ("open", "vendor", "none"), (True, False)):
        out = ev.decide_missing(web_ran, kind, structural)
        if structural:
            assert out == ev.FABRICATED
        elif kind == "none" or not web_ran:
            assert out == ev.NOT_CONFIRMED       # never a false red when the check could not run, or nothing to check
        else:
            assert out == ev.FABRICATED          # both searches ran and found nothing, vendor citations included


def test_a_mention_can_never_be_a_judgment_or_an_official_record():
    for domain in ("KANOON", "OFFICIAL", "TRUSTED", "OTHER"):
        assert ev.classify_page(domain, about_case=False) == ev.MENTION_ONLY
    assert ev.classify_page("OTHER", about_case=True) == ev.MENTION_ONLY
    assert ev.classify_page("KANOON", True) == ev.JUDGMENT_FULL_TEXT and ev.classify_page("OFFICIAL", True) == ev.OFFICIAL_RECORD
