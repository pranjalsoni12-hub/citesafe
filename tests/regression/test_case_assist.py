"""Case Assist: a Ratio Unconfirmed / Principle Not Found card gets a Scenario A (right case, wrong pinpoint) or Scenario B (principle absent,
replacement authority) RecommendationCard. Authorities come only from the search index and are fetched and corroborated; the model only rewords."""
import pytest

from src import case_assist as ca
from src import retrieval

CLAIM = "A running account contract's limitation period accrues only when the account is closed and the final bill is settled."

ANALYSIS = ("We hold that in a running account the limitation for the claim accrues only when the account is closed and the final bill is settled, "
            "and not on each individual running bill. ")
CITED = ("Union Builders vs State on 1 May, 2005\nBench: A, B\n\nJUDGMENT\n"
         + "The petitioner executed several works under the contract and raised bills. " * 30 + "\n\n"
         + "14. " + ANALYSIS + "The settled position of law is that the account remains open until final settlement. " * 2 + "\n\n"
         + "15. " + "Other matters were also canvassed at the Bar. " * 25 + "\n\nThe appeal is dismissed; we find no ground to interfere.")
UNRELATED = ("Union Builders vs State on 1 May, 2005\nBench: A, B\n\nJUDGMENT\n"
             + "The petitioner was dismissed from service after a disciplinary inquiry into misconduct. " * 40
             + "\n\nThe appeal is dismissed.")


def card_in(v, **kw):
    kw.setdefault("search_fn", lambda q: [])
    kw.setdefault("doc_fn", lambda u: CITED)
    return ca.build_cards(v, **kw)


def verdict(status="RATIO_UNCONFIRMED", url="https://indiankanoon.org/doc/1/"):
    return {"id": "c1", "verdict": status, "case_name": "Union Builders v. State", "citation": "(2005) 4 SCC 100", "reporter": "(2005) 4 SCC 100",
            "claim": CLAIM, "url": url, "court": "Supreme Court of India"}


# ---------- similarity ----------

def test_cosine_is_high_for_the_rule_and_low_for_a_different_subject():
    hi = retrieval.best_paragraph(CITED, CLAIM)
    lo = retrieval.best_paragraph(UNRELATED, CLAIM)
    assert hi and hi["similarity"] >= ca.SCENARIO_A_THRESHOLD
    assert lo is None or lo["similarity"] < ca.SCENARIO_A_THRESHOLD


def test_similarity_is_deterministic_and_bounded():
    a, b = retrieval.best_paragraph(CITED, CLAIM), retrieval.best_paragraph(CITED, CLAIM)
    assert a == b and 0.0 <= a["similarity"] <= 1.0
    assert retrieval.best_paragraph("", CLAIM) is None and retrieval.best_paragraph(CITED, "") is None


def test_a_disposition_paragraph_is_never_the_best_paragraph():
    t = "Opening words of the order.\n\n" + "The appeal is dismissed; we find no ground to interfere with a running account claim limitation."
    got = retrieval.best_paragraph(t, CLAIM)
    assert got is None or "no ground to interfere" not in got["snippet"]


# ---------- Scenario A ----------

def test_scenario_a_when_the_cited_judgment_carries_the_rule():
    cards = card_in(verdict())
    assert len(cards) == 1 and cards[0]["type"] == "SCENARIO_A_PINPOINT"
    c = cards[0]
    assert c["target_citation"]["pinpoint_paragraph"] == "14" and c["target_citation"]["reporter"] == "(2005) 4 SCC 100"
    assert "closed and the final bill is settled" in c["operative_ratio_excerpt"]
    assert c["is_premium_tier"] is False and c["actions"]["can_copy"] is True and c["actions"]["can_auto_replace"] is False
    assert "appeal is dismissed" not in c["operative_ratio_excerpt"]


def test_scenario_a_also_for_principle_not_found_on_a_verified_card():
    v = verdict("VERIFIED_GOOD_LAW")
    v["analysis"] = {"substance_verification": {"status": "PRINCIPLE_NOT_FOUND"}}
    assert card_in(v)[0]["type"] == "SCENARIO_A_PINPOINT"


@pytest.mark.parametrize("status", ["VERIFIED_GOOD_LAW", "FABRICATED_PRECEDENT", "UNVERIFIED_REFERENCE", "MISQUOTED_JUDGMENT", "EXISTENCE_CONFIRMED"])
def test_no_card_for_any_other_status(status):
    assert card_in(verdict(status)) == []


# ---------- Scenario B ----------

HIT_TEXT = ("Alpha Infra Ltd. vs Beta Corp on 9 March, 2012\nBench: A, B, C\nEquivalent citations: (2012) 7 SCC 55\n\nJUDGMENT\n"
            + "Facts were narrated in detail by the parties. " * 40 + "\n\n"
            + "21. " + ANALYSIS + "This is the settled law on the point. \n\nThe appeal is allowed.")
HIT = {"href": "https://indiankanoon.org/doc/77/", "title": "Alpha Infra Ltd. vs Beta Corp on 9 March, 2012", "body": "", "docsource": "Supreme Court of India"}
HC_HIT = {"href": "https://indiankanoon.org/doc/88/", "title": "Gamma vs Delta on 3 June, 2010", "body": "", "docsource": "Delhi High Court"}


def _docs(url):
    return {"https://indiankanoon.org/doc/1/": UNRELATED, "https://indiankanoon.org/doc/77/": HIT_TEXT,
            "https://indiankanoon.org/doc/88/": HIT_TEXT.replace("Alpha Infra Ltd. vs Beta Corp", "Gamma vs Delta")}.get(url)


def test_scenario_b_returns_a_fetched_corroborated_authority_with_the_disclaimer():
    queries = []

    def search(q):
        queries.append(q)
        return [HIT] if "supremecourt" in q else []
    cards = card_in(verdict(), doc_fn=_docs, search_fn=search)
    assert len(cards) == 1 and cards[0]["type"] == "SCENARIO_B_REPLACEMENT"
    c = cards[0]
    assert c["target_citation"]["case_name"] == "Alpha Infra Ltd. v. Beta Corp" and c["target_citation"]["reporter"] == "(2012) 7 SCC 55"
    assert c["target_citation"]["court"] == "Supreme Court of India" and c["target_citation"]["bench_strength"] == "Three-Judge Bench"
    assert c["target_citation"]["pinpoint_paragraph"] == "21"
    assert "closed and the final bill is settled" in c["operative_ratio_excerpt"] and c["disclaimer"]
    assert queries and all("doctypes:" in q for q in queries) and "supremecourt" in queries[0]
    assert "Union Builders" not in queries[0]   # the query is the proposition, never the cited case's party names


def test_court_tiers_are_searched_in_priority_order_and_stop_at_the_first_hit():
    seen = []

    def search(q):
        seen.append(q)
        return [HC_HIT] if "delhi" in q else []
    v = {**verdict(), "court": "Delhi High Court"}
    cards = card_in(v, doc_fn=_docs, search_fn=search)
    assert cards and cards[0]["target_citation"]["court"] == "Delhi High Court"
    assert "supremecourt" in seen[0] and "delhi" in seen[-1] and len(seen) <= 6


def test_a_hit_that_does_not_carry_the_rule_is_never_suggested():
    junk = {**HIT, "href": "https://indiankanoon.org/doc/1/"}   # fetches the unrelated judgment
    assert card_in(verdict(), doc_fn=_docs, search_fn=lambda q: [junk]) == []


def test_the_cited_judgment_itself_is_never_its_own_replacement():
    same = {**HIT, "href": "https://indiankanoon.org/doc/1/"}
    assert card_in(verdict(), doc_fn=lambda u: UNRELATED, search_fn=lambda q: [same]) == []


def test_no_search_hit_means_no_card_and_no_model_call():
    called = []
    assert card_in(verdict(), doc_fn=_docs, draft_fn=lambda *a: called.append(a)) == [] and not called


def test_a_second_authority_goes_in_the_drawer():
    h2 = {**HIT, "href": "https://indiankanoon.org/doc/88/", "title": "Gamma vs Delta on 3 June, 2010", "docsource": "Supreme Court of India"}
    cards = card_in(verdict(), doc_fn=_docs, search_fn=lambda q: [HIT, h2] if "supremecourt" in q else [])
    assert len(cards[0]["alternates"]) == 1 and cards[0]["alternates"][0]["target_citation"]["case_name"] == "Gamma v. Delta"


def test_larger_bench_ranks_first():
    big = HIT_TEXT.replace("Bench: A, B, C", "Bench: A, B, C, D, E")
    docs = {"https://indiankanoon.org/doc/1/": UNRELATED, "https://indiankanoon.org/doc/77/": HIT_TEXT, "https://indiankanoon.org/doc/88/": big}
    h2 = {**HIT, "href": "https://indiankanoon.org/doc/88/", "title": "Gamma vs Delta on 3 June, 2010"}
    c = card_in(verdict(), doc_fn=docs.get, search_fn=lambda q: [HIT, h2] if "supremecourt" in q else [])[0]
    assert c["target_citation"]["bench_strength"] == "Constitution Bench"


@pytest.mark.parametrize("header,expected", [("Bench: A, B", "Division Bench"), ("Bench: A, B, C", "Three-Judge Bench"),
                                             ("Bench: A, B, C, D, E", "Constitution Bench"), ("", None)])
def test_bench_strength_from_the_header(header, expected):
    assert ca.bench_strength(f"X vs Y on 1 May, 2000\n{header}\n\nJUDGMENT") == expected


# ---------- drafting: the model only rewords; drift falls back to the verbatim excerpt ----------

def test_a_faithful_model_draft_is_used():
    def draft(claim, excerpt, target):
        return {"formulation": "It is submitted that limitation runs from closure.", "draft": f'See {target}: "{excerpt}"'}
    c = card_in(verdict(), draft_fn=draft)[0]
    assert c["advocate_style_formulation"].startswith("It is submitted") and c["operative_ratio_excerpt"] in c["ready_to_insert_draft_text"]


def test_a_drifting_draft_falls_back_to_the_verbatim_excerpt_and_keeps_the_card():
    def draft(claim, excerpt, target):
        return {"formulation": "x", "draft": 'The Court held "limitation never runs against the State" in this case.'}
    c = card_in(verdict(), draft_fn=draft)[0]
    assert "never runs against the State" not in c["ready_to_insert_draft_text"]
    assert c["operative_ratio_excerpt"] in c["ready_to_insert_draft_text"] and c["advocate_style_formulation"]


def test_a_failing_model_keeps_the_card_with_the_template_draft():
    def boom(*a):
        raise RuntimeError("quota")
    c = card_in(verdict(), draft_fn=boom)[0]
    assert c["ready_to_insert_draft_text"] and c["advocate_style_formulation"]


# ---------- safety ----------

def test_a_failure_never_alters_the_verdict_and_is_silent():
    v = verdict()
    before = dict(v)

    def boom(u):
        raise OSError("down")
    out = ca.add_case_assist(v, doc_fn=boom, search_fn=lambda q: [])
    assert out["case_assist"] == [] and {k: out[k] for k in before} == before


def test_the_card_has_every_schema_key_and_is_deterministic():
    keys = {"id", "type", "is_premium_tier", "issue_or_ground_anchor", "framing_reason", "advocate_style_formulation", "target_citation",
            "operative_ratio_excerpt", "ready_to_insert_draft_text", "actions"}
    a, b = card_in(verdict())[0], card_in(verdict())[0]
    assert keys <= set(a) and a == b and {"case_name", "reporter", "court"} <= set(a["target_citation"])


def test_a_card_without_a_judgment_url_or_text_is_empty():
    assert card_in(verdict(url=None)) == []
    assert card_in(verdict(), doc_fn=lambda u: None) == []


def test_legacy_runs_load_with_an_empty_case_assist():
    from src import userdb
    out = userdb.upgrade_legacy({"verdicts": [{"id": "c1", "verdict": "VERIFIED_GOOD_LAW", "claim": "x", "citation": "(2000) 1 SCC 1"}]})
    assert out["verdicts"][0]["case_assist"] == []


# ---------- Stage 1: legal-term distillation, query ladder, whole-sentence pinpoints ----------

POLLUTED = ("1 — VALIDITY OF THE SUPPLEMENTARY AGREEMENT: COERCION AND UNDUE INFLUENCE A. NHAI's Argument NHAI contends that the Supplementary "
            "Agreement dated 01.08.2022 contains a full-and-final settlement which extinguishes all present claims of the Contractor, including "
            "for prolongation, time-related costs and variation-related claims, and that it was executed freely, voluntarily and with full "
            "knowledge of its implications, applying the four-factor test.")


def test_polluted_claim_distils_to_legal_terms_from_its_own_words():
    terms = ca.legal_terms(POLLUTED)
    low = POLLUTED.lower()
    assert terms and all(t.lower() in low for t in terms)
    assert "undue influence" in terms and "supplementary agreement" in terms
    assert not any(x in " ".join(terms).lower() for x in ("nhai", "contends", "argument", "01.08"))


def test_distilling_is_deterministic_and_bounded():
    assert ca.legal_terms(POLLUTED) == ca.legal_terms(POLLUTED) and len(ca.legal_terms(POLLUTED)) <= 4
    assert ca.legal_terms("") == [] and ca.legal_terms("1 — THE") == []


def test_model_terms_not_in_the_claim_are_dropped():
    got = ca.legal_terms(POLLUTED, terms_fn=lambda c: ["economic duress", "undue influence", "Coercion"])
    assert "economic duress" not in got and "undue influence" in got and "coercion" in [g.lower() for g in got]


def test_a_failing_model_falls_back_to_the_deterministic_terms():
    def boom(c):
        raise RuntimeError("quota")
    assert ca.legal_terms(POLLUTED, terms_fn=boom) == ca.legal_terms(POLLUTED)


def test_scenario_b_finds_an_authority_for_a_polluted_claim_through_the_ladder():
    seen = []

    def search(q):   # only a SHORT phrase query answers, as a real index does when every word must match
        seen.append(q)
        body = q.split(" doctypes:")[0]
        return [HIT] if "supremecourt" in q and len(body.replace('"', "").split()) <= 3 else []
    v = {**verdict(), "claim": ("1 — VALIDITY OF THE SUPPLEMENTARY AGREEMENT: COERCION AND UNDUE INFLUENCE A. NHAI's Argument NHAI contends that the "
                                "Supplementary Agreement signed under coercion and undue influence does not bar further claims.")}
    doc = HIT_TEXT.replace(ANALYSIS, "We hold that the Supplementary Agreement signed under coercion and undue influence is voidable and does not bar further claims. ")
    cards = ca.build_cards(v, doc_fn=lambda u: UNRELATED if u.endswith("/1/") else doc, search_fn=search)
    assert cards and cards[0]["type"] == "SCENARIO_B_REPLACEMENT" and len(seen) <= 6
    assert all("NHAI" not in q and "contends" not in q for q in seen)


def test_the_ladder_stops_at_the_first_rung_that_answers():
    seen = []

    def search(q):
        seen.append(q)
        return [HIT]
    card_in(verdict(), doc_fn=_docs, search_fn=search)
    assert len(seen) == 1


def test_search_count_is_capped():
    seen = []
    card_in(verdict(), doc_fn=_docs, search_fn=lambda q: seen.append(q) or [])
    assert 1 <= len(seen) <= 6


@pytest.mark.parametrize("text,ok", [
    ("We hold that the limitation for the claim accrues only when the account is closed.", True),
    ("starter, it was vitiated by economic duress, and that the", False),
    ("Short one.", False),
    ("1. We hold that the limitation for the claim accrues only when the account is closed.", True),
    ("and that the limitation for the claim accrues only when the account is closed.", False),
])
def test_is_complete_sentence(text, ok):
    assert retrieval.is_complete_sentence(text) is ok


def test_a_fragment_is_never_a_pinpoint_and_the_card_falls_to_scenario_b():
    frag = ("Union Builders vs State on 1 May, 2005\nBench: A, B\n\nJUDGMENT\n" + "Facts of the case were narrated. " * 40 + "\n\n"
            "39. starter, it was vitiated by economic duress, and that the\n\nThe appeal is dismissed.")
    v = {**verdict(), "claim": "A supplementary agreement extracted from a dependent contractor is vitiated by economic duress."}
    cards = ca.build_cards(v, doc_fn=lambda u: frag, search_fn=lambda q: [])
    assert all(c["type"] != "SCENARIO_A_PINPOINT" for c in cards)


def test_a_maxim_alone_is_not_a_pinpoint_for_a_longer_proposition():
    t = ("X vs Y on 1 May, 2005\nBench: A, B\n\nJUDGMENT\n" + "Facts of the case were narrated at length. " * 40 + "\n\n"
         "6. Further, necessitas non habet legem is an old age maxim which means necessity knows no law.\n\nThe appeal is dismissed.")
    v = {**verdict(), "claim": ("A contractor dependent on release of admitted dues who signs a no-demand certificate under the employer's dictate, "
                                "if shown to be a product of necessity or coercion, does not foreclose further claims.")}
    assert all(c["type"] != "SCENARIO_A_PINPOINT" for c in ca.build_cards(v, doc_fn=lambda u: t, search_fn=lambda q: []))
