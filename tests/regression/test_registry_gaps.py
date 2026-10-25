"""Two registry gaps found while building the golden set (2026-10-24), each confirmed on IndianKanoon:
- Associate Builders (2015) 3 SCC 49 was not a landmark of the 2015 arbitration entry although Ssangyong did away with parts of it; Ssangyong
  also KEPT parts of it, so the landmark carries the points that survive (`Landmark.survives`) and those are never red. (CS-D05)
- Katta Sujatha Reddy (25 August 2022) was recalled on review (2024 INSC 861): it is no longer the registry's governing authority, and a recall
  on review of the same dispute in the same court is REVERSED. (CS-C06)"""
import pytest

from src import authority_auditor as aa
from src import statutory_registry as sr
from tests.regression.cases import (ASSOCIATE_BUILDERS, CITED_BY_RANK_CASES, KATTA, KATTA_CLAIM, KATTA_DOC_ID, KATTA_REVIEW_TEXT, KATTA_REVIEW_TITLE, KATTA_TEXT,
                                    REGISTRY_CASES)

SC = "Supreme Court of India"


def card(base, claim, **kw):
    return {"id": "c1", "verdict": "VERIFIED_GOOD_LAW", "claim": claim, "judgment_holding_snippet": "the relied-on paragraph", **base, **kw}


# ---------- Associate Builders ----------

@pytest.mark.parametrize("case", REGISTRY_CASES, ids=[c[0] for c in REGISTRY_CASES])
def test_associate_builders_rows(case):
    _id, base, claim, expected = case
    hit = aa.check_statutory_volatility(card(base, claim), claim)
    assert (hit["verdict"] if hit else None) == expected


def test_associate_builders_is_a_landmark_by_id_and_both_reports():
    lm = next(l for l in sr.ARBITRATION_2015.landmarks if "Associate Builders" in l.case_name)
    assert lm.ik_doc_ids == ["31621011"] and {"(2015) 3 SCC 49", "AIR 2015 SC 620"} <= set(lm.citations) and lm.survives


def test_the_dead_point_of_associate_builders_is_superseded_after_the_models_concurrence():
    aa._CACHE.clear()
    claim = REGISTRY_CASES[0][2]
    sup = {"treatment": "SUPERSEDED_BY_STATUTE", "affects_user_proposition": True, "struck_down_point": "", "still_good_for": "", "reason": "r",
           "treated_by": ""}
    b = aa.audit(card(ASSOCIATE_BUILDERS, claim), doc_fn=lambda u: "X vs Y on 1 May, 2000\nBench: A, B\n\nfiller", search_fn=lambda q: [],
                 judge_fn=lambda *a: sup, today="2026-10-24")
    assert b["treatment_status"] == "SUPERSEDED_BY_STATUTE" and "Associate Builders" in b["status_analysis"] + str(b.get("statutory_override"))


def test_survives_never_reaches_other_landmarks():
    """Saw Pipes has no surviving 'possible view' carve-out: its broad public-policy reading still triggers."""
    saw = dict(case_name="Oil and Natural Gas Corporation Ltd. v. Saw Pipes Ltd.", citation="(2003) 5 SCC 705", reporter="(2003) 5 SCC 705", court=SC,
               title="Oil & Natural Gas Corporation Ltd vs Saw Pipes Ltd on 17 April, 2003", url="https://indiankanoon.org/doc/919241/")
    claim = REGISTRY_CASES[3][2]
    assert aa.check_statutory_volatility(card(saw, claim), claim)["verdict"] == "trigger"


# ---------- Katta Sujatha Reddy: no longer the registry's authority ----------

def _authorities():
    out = []
    for e in sr.REGISTRY:
        out += [e.recognised_in, e.governing] + [i.governing for i in e.issues if i.governing]
    return out


def test_no_registry_entry_rests_on_the_recalled_judgment():
    assert all(KATTA_DOC_ID not in a.url for a in _authorities())
    note = sr.SPECIFIC_RELIEF_2018.transition_note
    assert "2024 INSC 861" in note and "recalled" in note
    assert sr.SPECIFIC_RELIEF_2018.governing.url == "https://indiankanoon.org/doc/35702503/"


# ---------- Katta Sujatha Reddy: a recall on review is REVERSED ----------

def _review_world(review_title=KATTA_REVIEW_TITLE, review_text=KATTA_REVIEW_TEXT, court=SC, url="https://indiankanoon.org/doc/35702503/"):
    hit = {"href": url, "title": review_title, "docsource": court, "publishdate": "2024-11-08", "body": "we recall the judgment of this Court"}

    def doc_fn(u):
        return KATTA_TEXT if KATTA_DOC_ID in u else (review_text if u == url else "")
    return (lambda q: [hit]), doc_fn


REVERSE = {"treatment": "REVERSED", "affects_user_proposition": True, "struck_down_point": "the whole judgment", "still_good_for": "", "reason": "r",
           "treated_by": "", "later_court_held": "The review court recalled the judgment.", "effect_on_you": "Do not cite it."}


def run_katta(search_fn, doc_fn, judge=lambda *a: REVERSE):
    aa._CACHE.clear()
    return aa.audit(card(KATTA, KATTA_CLAIM), doc_fn=doc_fn, search_fn=search_fn, judge_fn=judge, today="2026-10-24")


def test_a_recall_on_review_of_the_same_dispute_is_reversed():
    b = run_katta(*_review_world())
    assert b["treatment_status"] == "REVERSED"


def test_the_recall_paragraph_names_the_case_by_its_decision_date_in_the_same_dispute():
    named = aa.dated_reference("2022-08-25")
    assert named("we recall the judgment of this Court dated 25 August 2022") and named("the order dated 25.08.2022 is recalled")
    assert not named("we recall the judgment of this Court dated 26 August 2022")


def test_to_recall_a_clause_is_not_a_reversal():
    assert "reverse" not in aa.treatment_families("To recall, Clause 21 stipulates that the parties are not concerned with the consideration.")
    assert "reverse" in aa.treatment_families("We recall the judgment of this Court dated 25 August 2022.")
    assert "reverse" in aa.treatment_families("The review petitions are allowed in the above terms.")


def test_another_dispute_recalling_a_judgment_of_that_date_is_not_a_reversal():
    other = "Alpha Traders vs Beta Estates on 8 November, 2024"
    b = run_katta(*_review_world(review_title=other, review_text=KATTA_REVIEW_TEXT.replace(KATTA_REVIEW_TITLE, other)
                                 .replace("M/s Siddamsetty Infra Projects Pvt. Ltd.", "Alpha Traders").replace("Katta Sujatha Reddy & Ors.", "Beta Estates")))
    assert b is None or b["treatment_status"] != "REVERSED"


def test_a_lower_court_in_the_same_dispute_cannot_reverse_the_supreme_court():
    hc = KATTA_REVIEW_TEXT.replace("IN THE SUPREME COURT OF INDIA", "IN THE HIGH COURT FOR THE STATE OF TELANGANA")
    b = run_katta(*_review_world(review_text=hc, court="Telangana High Court"))
    assert b is None or b["treatment_status"] != "REVERSED"


def test_the_review_gate_is_only_for_a_reversal():
    """A same-dispute review bench smaller than the cited bench may recall the judgment, but it still cannot 'overrule' it."""
    over = {**REVERSE, "treatment": "OVERRULED"}
    b = run_katta(*_review_world(), judge=lambda *a: over)
    assert b is None or b["treatment_status"] != "OVERRULED"


def test_the_prompt_and_query_know_a_recall():
    assert "recalls" in aa._PROMPT and "recalled" in aa.TREATMENT_QUERY and '"review petition"' in aa.TREATMENT_QUERY


def test_a_review_the_cited_by_search_never_returns_is_found_by_its_parties():
    """Live 2026-10-24: IndianKanoon does not list the review (doc 35702503) among the judgments citing Katta, so no cited-by query returns it.
    One same-dispute title search finds it; only later judgments between the same parties, in the cited court, are kept."""
    queries = []
    review = {"href": "https://indiankanoon.org/doc/35702503/", "title": KATTA_REVIEW_TITLE, "docsource": SC, "publishdate": "2024-11-08", "body": ""}
    stranger = {"href": "https://indiankanoon.org/doc/777/", "title": "Katta Sujatha Reddy vs State Of Telangana on 1 March, 2025", "docsource": SC,
                "publishdate": "2025-03-01", "body": ""}

    def search(q):
        queries.append(q)
        return [review, stranger] if q.startswith("title:") else []
    _, doc_fn = _review_world()
    b = run_katta(search, doc_fn)
    assert b["treatment_status"] == "REVERSED"
    assert any(q == 'title: "Katta Sujatha Reddy" doctypes: supremecourt' for q in queries)
    aa._CACHE.clear()
    got = aa.citing_candidates(KATTA_DOC_ID, "2022-08-25", search, doc_fn, "Katta Sujatha Reddy", case_name=KATTA["case_name"], court=SC)
    assert [c["url"] for c in got] == ["https://indiankanoon.org/doc/35702503/"]      # not another dispute of one party


# ---------- root-cause pass 2026-10-25: the overruling judgment was found but never read (CS-C01, CS-B15) ----------

def _hit(did, title, date, body=""):
    return {"href": f"https://indiankanoon.org/doc/{did}/", "title": f"{title} on {date}", "docsource": SC, "publishdate": date, "body": body}


def test_indiankanoons_own_relevance_order_keeps_an_old_larger_bench_among_those_read():
    """Live: the name + adverse-words query returned Kesavananda 2nd, but ranking by headline wording then LATEST date dropped the 1973
    judgment behind five 2008-2011 ones whose headlines carried treatment words."""
    first = [_hit(43475503, "Mrs. Maneka Gandhi vs Union Of India", "1978-01-25"), _hit(257876, "Kesavananda Bharati vs State Of Kerala", "1973-04-24")]
    later = [_hit(900 + i, f"Later Party {i} vs State", f"20{10 + i}-01-0{i + 1}", body="the decision was overruled") for i in range(6)]

    def search(q):
        return first if q.startswith('"I.C. Golak Nath"') and "supremecourt" in q else later
    aa._CACHE.clear()
    got = [aa.doc_id(c["url"]) for c in aa.citing_candidates("120358", "1967-02-27", search, lambda u: "", "I.C. Golak Nath",
                                                             case_name="I.C. Golak Nath v. State of Punjab", court=SC)]
    assert "257876" in got and len(got) == aa.MAX_CITING


def test_held_not_to_be_good_law_is_overrule_wording():
    assert "overrule" in aa.treatment_families("The view was held not to be good law by an eleven-judge Bench.")


GOLAKNATH_TEXT = ("Kesavananda Bharati Sripadagalvaru vs State Of Kerala on 24 April, 1973\nBench: A, B, C, D, E, F, G, H, I, J, K, L\n\n"
                  "10. In the third case namely Golak Nath v. State of Punjab [1967] (2) S.C.R. 762 the majority held that Parliament had no power.\n\n"
                  "11. Therefore, the majority view in Golak Nath case overruled the view in Shankari Prasad case.\n\n"
                  "12. The bench considered other matters at length before turning to the reference.\n\n"
                  "13. The arguments on the 24th Amendment were heard over many days.\n\n"
                  "2063. Let me summarise the discussion: (1) The majority decision in Golaknath is not correct and should be overruled.")


def test_a_joined_spelling_names_the_case_and_the_case_as_object_is_the_window_read():
    cites, sides = ["air1967sc1643", "1967scr2762"], [["golak", "nath"], ["state", "punjab"]]
    ws = aa.windows(GOLAKNATH_TEXT, cites, sides, [["golak", "nath"]])
    assert any("Golaknath is not correct" in w["text"] for w in ws)          # 'Golaknath' (one word) names it
    best = aa.best_window(ws, [["golak", "nath"]])
    assert "Golaknath is not correct and should be overruled" in best["text"]   # the case overruled, not the case overruling another


def _served(cited_id, name, hits_by_query):
    """IndianKanoon as it answered on 2026-10-25: the i-th cited-by query, then the title search, each gets its recorded hit list."""
    queries = aa._queries(cited_id, name) + [f'title: "{name}" doctypes: supremecourt']

    def search(q):
        rows = hits_by_query[queries.index(q)] if q in queries else []
        return [{"href": f"https://indiankanoon.org/doc/{d}/", "title": t, "docsource": court, "publishdate": date, "body": "overruled" if sig else ""}
                for d, t, court, date, sig in rows]
    return search


@pytest.mark.parametrize("case", CITED_BY_RANK_CASES, ids=[c[0] for c in CITED_BY_RANK_CASES])
def test_the_reserved_slots_use_the_combined_rank_across_the_three_searches(case):
    """Live CS-C01 (2026-10-25): on IndianKanoon copy 21266288 Kesavananda is 3rd / 1st / 2nd, so query 0's top two alone dropped it. The
    combined rank keeps it on both copies of Golak Nath and keeps Puttaswamy for ADM Jabalpur; five judgments are still read."""
    _id, cited_id, cited_date, name, case_name, hits, must_read, slots = case
    aa._CACHE.clear()
    got = aa.citing_candidates(cited_id, cited_date, _served(cited_id, name, hits), lambda u: "", name, case_name=case_name, court=SC)
    ids = [aa.doc_id(c["url"]) for c in got]
    assert must_read <= set(ids) and len(ids) == aa.MAX_CITING
    assert {aa.doc_id(c["url"]) for c in got if c.get("_slot")} == set(slots)


def test_fused_rank_rewards_a_judgment_every_search_ranks_high():
    assert aa.fused_rank({0: 2, 1: 0, 2: 1}) > aa.fused_rank({0: 0}) > aa.fused_rank({0: 1})
    assert aa.fused_rank({}) == 0


def test_a_joined_spelling_never_reaches_an_institutional_side():
    named = aa._namer("Golak Nath v. State of Punjab was decided in 1967.", ["air1967sc1643"], [["golak", "nath"], ["state", "punjab"]], [["golak", "nath"]])
    assert named("The majority decision in Golaknath is not correct.") and not named("The statepunjab notification was issued.")
