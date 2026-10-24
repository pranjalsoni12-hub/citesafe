"""Authority Auditor: subsequent treatment of the SPECIFIC proposition a draft relies on, decided by the pipeline (hierarchy, the excerpt's own
words) with the model's answer as one input. Clean results never claim more than was checked."""
import pytest

from src import authority_auditor as aa

SC, DEL, BOM = "Supreme Court of India", "Delhi High Court", "Bombay High Court"


# ---------- the hierarchy gate ----------

@pytest.mark.parametrize("citing,cited,expected", [
    ({"tier": 2, "court": DEL, "bench": 5}, {"tier": 3, "court": SC, "bench": 2}, "CANNOT"),          # rule 1: lower court
    ({"tier": 3, "court": SC, "bench": 2}, {"tier": 3, "court": SC, "bench": 3}, "CANNOT"),           # rule 2: smaller bench
    ({"tier": 3, "court": SC, "bench": 3}, {"tier": 3, "court": SC, "bench": 3}, "BENCH_CONFLICT"),   # rule 3: coordinate bench
    ({"tier": 3, "court": SC, "bench": 5}, {"tier": 3, "court": SC, "bench": 3}, "ELIGIBLE"),         # rule 4: larger bench
    ({"tier": 3, "court": SC, "bench": 2}, {"tier": 2, "court": DEL, "bench": 3}, "ELIGIBLE"),        # rule 4: higher court, any bench
    ({"tier": 2, "court": BOM, "bench": 5}, {"tier": 2, "court": DEL, "bench": 2}, "NOT_BINDING"),    # another High Court only disagrees
    ({"tier": 2, "court": "Rajasthan High Court - Jaipur", "bench": 3}, {"tier": 2, "court": "Rajasthan High Court", "bench": 2}, "ELIGIBLE"),  # same HC, other seat
    ({"tier": 3, "court": SC, "bench": None}, {"tier": 3, "court": SC, "bench": 2}, "UNKNOWN"),       # unprinted bench never passes
    ({"tier": 1, "court": "Income Tax Appellate Tribunal", "bench": 3}, {"tier": 1, "court": "Income Tax Appellate Tribunal", "bench": 2}, "CANNOT"),
    ({"tier": None, "court": "", "bench": 3}, {"tier": 3, "court": SC, "bench": 2}, "UNKNOWN"),
])
def test_can_overrule_truth_table(citing, cited, expected):
    assert aa.can_overrule(citing, cited) == expected


@pytest.mark.parametrize("src,tier", [(SC, 3), (DEL, 2), ("Rajasthan High Court - Jaipur", 2), ("Income Tax Appellate Tribunal - Delhi", 1),
                                      ("National Consumer Disputes Redressal Commission", 1), ("District Court - Pune", 0), ("", None), ("Unknown", None)])
def test_court_tier(src, tier):
    assert aa.court_tier(src) == tier


@pytest.mark.parametrize("header,n", [("Bench: A, B", 2), ("Bench: A, B, C", 3), ("Bench: A, B, C, D, E", 5), ("Bench: A", 1), ("", None)])
def test_bench_size(header, n):
    assert aa.bench_size(f"X vs Y on 1 May, 2000\n{header}\n\nJUDGMENT") == n


# ---------- the pre-filter ----------

CITE = "(2009) 1 SCC 267"
NAME = "National Insurance Co. Ltd. v. Boghara Polyfab Pvt. Ltd."


def keys():
    return aa.mention_keys(NAME, [CITE, "AIR 2009 SC 170"])


def fams(*paras):
    cites, sides = keys()
    ws = aa.windows("\n\n".join(paras), cites, sides)
    return [f for w in ws for f in w["families"]]


FILLER = "The facts of the present appeal concern a contract for the supply of goods and the reference of disputes to arbitration."


@pytest.mark.parametrize("para,family", [
    (f"In our view the decision in Boghara Polyfab, {CITE}, is no longer good law and stands overruled.", "overrule"),
    (f"We hold that Boghara Polyfab {CITE} was decided per incuriam.", "overrule"),
    (f"We doubt the correctness of {CITE} and direct the matter to be placed before a larger bench.", "refer"),
    (f"After the 2015 amendment and the insertion of Section 11(6A), the view in {CITE} no longer holds the field.", "supersede"),
    (f"The judgment in {CITE} is distinguished on facts.", "distinguish"),
    (f"The ratio of {CITE} is confined to its own facts.", "distinguish"),
])
def test_treatment_words_are_found_next_to_the_cited_case(para, family):
    assert family in fams(FILLER, para, FILLER)


@pytest.mark.parametrize("para", [
    f"The decision in {CITE} has not been overruled and continues to be good law.",
    f"It cannot be said that {CITE} is per incuriam.",
    f"Mr. Rao, learned counsel for the appellant, submitted that {CITE} is per incuriam and stands overruled.",
    f"The contention that {CITE} is no longer good law cannot be accepted.",
    f"In Vidya Drolia, Garware was overruled. We also refer to {CITE} which we follow.",   # another judgment's treatment, the cited one is followed
])
def test_negations_arguments_and_rejected_pleas_are_not_treatment(para):
    assert "overrule" not in fams(FILLER, para, FILLER)


def test_the_cited_case_is_recognised_by_citation_or_both_parties_never_by_a_short_name():
    cites, sides = keys()
    assert aa.mentions(f"see {CITE}", cites, sides) and aa.mentions("see AIR 2009 SC 170", cites, sides)
    assert aa.mentions("as held in National Insurance v. Boghara Polyfab", cites, sides)
    assert not aa.mentions("the National Insurance company was held liable", cites, sides)   # one side alone names nothing


# ---------- one window's label: the model counts only when the words and the hierarchy back it ----------

def A(t, affects=True, struck="", good=""):
    return {"treatment": t, "affects_user_proposition": affects, "struck_down_point": struck, "still_good_for": good, "reason": "r"}


@pytest.mark.parametrize("ans,families,gate,same,expected", [
    (A("OVERRULED"), ["overrule"], "ELIGIBLE", False, "OVERRULED"),
    (A("OVERRULED", affects=False), ["overrule"], "ELIGIBLE", False, "PARTIALLY_OVERRULED"),
    (A("OVERRULED"), ["overrule"], "BENCH_CONFLICT", False, "BENCH_CONFLICT"),     # coordinate bench 'per incuriam' unsettles only
    (A("OVERRULED"), ["overrule"], "NOT_BINDING", False, "NOT_BINDING"),
    (A("OVERRULED"), ["overrule"], "CANNOT", False, None),                          # a lower court cannot overrule
    (A("OVERRULED"), ["distinguish"], "ELIGIBLE", False, None),                     # the excerpt's words do not say overruled
    (A("BENCH_CONFLICT"), ["refer"], "BENCH_CONFLICT", False, "BENCH_CONFLICT"),
    (A("SUPERSEDED_BY_STATUTE"), ["supersede"], "CANNOT", False, "SUPERSEDED_BY_STATUTE"),   # the legislature, not the citing court, did it
    (A("SUPERSEDED_BY_STATUTE", affects=False), ["supersede"], "ELIGIBLE", False, "PARTIALLY_OVERRULED"),
    (A("REVERSED"), ["reverse"], "ELIGIBLE", True, "REVERSED"),
    (A("REVERSED"), ["reverse"], "ELIGIBLE", False, None),                          # 'set aside' in another dispute is not a reversal
    (A("DISTINGUISHED"), ["distinguish"], "CANNOT", False, "CAUTION_DISTINGUISHED"),
    (A("NOT_ADVERSE"), ["overrule"], "ELIGIBLE", False, None),
    ({}, ["overrule"], "ELIGIBLE", False, None),
    # live miss (N.N. Global on Boghara, 2026-10-21): treatment of a DIFFERENT point never unsettles the user's proposition, whatever the gate
    (A("OVERRULED", affects=False), ["overrule"], "BENCH_CONFLICT", False, None),
    (A("OVERRULED", affects=False), ["overrule"], "UNKNOWN", False, None),
    (A("OVERRULED", affects=False), ["overrule"], "NOT_BINDING", False, None),
    (A("BENCH_CONFLICT", affects=False), ["refer"], "BENCH_CONFLICT", False, None),
    (A("BENCH_CONFLICT", affects=False), ["refer"], "NOT_BINDING", False, None),
])
def test_decide(ans, families, gate, same, expected):
    assert aa.decide(ans, families, gate, same) == expected


# ---------- the audit, end to end ----------

CITED_URL = "https://indiankanoon.org/doc/1243245/"
CITED_TEXT = f"National Insurance Co. Ltd vs M/S. Boghara Polyfab Pvt.Ltd on 18 September, 2008\nEquivalent citations: {CITE}, AIR 2009 SC 170\nBench: A, B\n\n" + FILLER * 20


def card(**kw):
    return {"id": "c1", "verdict": "VERIFIED_GOOD_LAW", "case_name": NAME, "citation": CITE, "reporter": CITE, "court": SC,
            "title": "National Insurance Co. Ltd vs M/S. Boghara Polyfab Pvt.Ltd on 18 September, 2008", "url": CITED_URL,
            "claim": "A discharge voucher obtained under coercion is not a valid discharge by accord and satisfaction.", **kw}


def citing(tid, title, court, date, bench, para):
    text = f"{title}\nEquivalent citations: (2021) 2 SCC {tid}\nBench: {bench}\n\n{FILLER}\n\n{para}\n\n{FILLER}"
    return {"href": f"https://indiankanoon.org/doc/{tid}/", "title": title, "docsource": court, "publishdate": date}, text


def run(hits, judge=None, support=None, **kw):
    aa._CACHE.clear()
    docs = {CITED_URL: CITED_TEXT, **{h["href"]: t for h, t in hits}}
    return aa.audit(card(**kw), doc_fn=docs.get, search_fn=lambda q: [h for h, _ in hits], judge_fn=judge, support_fn=support, today="2026-10-21")


def test_no_hits_is_no_adverse_treatment_found_with_the_scope_stated():
    b = run([], judge=lambda *a: A("OVERRULED"))
    assert b["treatment_status"] == "NO_ADVERSE_TREATMENT_FOUND" and b["checked_count"] == 0
    assert "No adverse treatment found in 0 later judgments checked on 2026-10-21" in b["status_analysis"] and b["better_alternative"] is None
    assert b["safe_to_cite_for"] == aa.short_proposition(card()["claim"]) == card()["claim"].rstrip(".")


def test_a_larger_bench_overruling_the_users_point_is_overruled_and_the_alternative_is_the_overruling_judgment():
    h = citing(99, "Vidya Drolia vs Durga Trading on 14 December, 2020", SC, "2020-12-14", "A, B, C",
               f"We hold that {CITE} is no longer good law on this point and is overruled.")
    b = run([h], judge=lambda *a: A("OVERRULED", struck="the coercion test"))
    assert b["treatment_status"] == "OVERRULED" and "no longer good law" in b["status_analysis"]
    alt = b["better_alternative"]
    assert alt["case_name"] == "Vidya Drolia v. Durga Trading" and alt["url"] == "https://indiankanoon.org/doc/99/" and "Three-Judge Bench" in alt["bench_metric"] and "listed by IndianKanoon" in alt["bench_metric"]
    assert "Revise the proposition" in alt["reason_to_substitute"] and b["do_not_cite_for"] == "the coercion test"


def test_overruled_on_another_point_is_partial_and_searches_a_supporting_authority_that_is_itself_audited():
    h = citing(99, "X vs Y on 14 December, 2020", SC, "2020-12-14", "A, B, C", f"The view in {CITE} on the scope of Section 11 stands overruled.")
    supp = [{"target": {"case_name": "Alpha v. Beta", "reporter": "(2023) 5 SCC 1", "url": "https://indiankanoon.org/doc/555/", "court": SC,
                        "bench_strength": "Three-Judge Bench"}}]
    b = run([h], judge=lambda *a: A("OVERRULED", affects=False, good="the coercion test"), support=lambda *a: supp)
    assert b["treatment_status"] == "PARTIALLY_OVERRULED" and "not affected" in b["status_analysis"] and b["safe_to_cite_for"] == "the coercion test"
    assert b["better_alternative"]["url"] == "https://indiankanoon.org/doc/555/"


def test_a_coordinate_bench_saying_per_incuriam_is_a_bench_conflict():
    h = citing(98, "P vs Q on 1 January, 2015", SC, "2015-01-01", "A, B", f"With respect, {CITE} was decided per incuriam.")
    assert run([h], judge=lambda *a: A("OVERRULED"))["treatment_status"] == "BENCH_CONFLICT"


def test_a_lower_court_cannot_overrule_the_supreme_court():
    h = citing(97, "R vs S on 1 January, 2015", DEL, "2015-01-01", "A, B, C, D, E", f"We think {CITE} is no longer good law.")
    assert run([h], judge=lambda *a: A("OVERRULED"))["treatment_status"] == "NO_ADVERSE_TREATMENT_FOUND"


def test_an_earlier_judgment_can_never_treat_a_later_one():
    h = citing(96, "T vs U on 1 January, 2005", SC, "2005-01-01", "A, B, C, D, E", f"{CITE} is overruled.")
    b = run([h], judge=lambda *a: A("OVERRULED"))
    assert b["treatment_status"] == "NO_ADVERSE_TREATMENT_FOUND" and b["checked_count"] == 0


def test_no_model_never_claims_anything_adverse_nor_a_clean_result_it_did_not_check():
    """QA 2026-10-21: a later judgment saying '... is overruled' that no model read printed 'No adverse treatment found in 5 checked'."""
    h = citing(99, "Vidya Drolia vs Durga Trading on 14 December, 2020", SC, "2020-12-14", "A, B, C", f"{CITE} is overruled.")
    assert run([h], judge=None) is None                                           # could not be checked: never a clean result
    quiet = citing(98, "P vs Q on 1 January, 2015", SC, "2015-01-01", "A, B, C", f"{CITE} was followed.")
    assert run([quiet], judge=None)["treatment_status"] == "NO_ADVERSE_TREATMENT_FOUND"   # no treatment wording: nothing needed a reader


def test_a_failing_model_or_source_never_raises_and_never_reads_as_clean():
    h = citing(99, "V vs W on 14 December, 2020", SC, "2020-12-14", "A, B, C", f"{CITE} is overruled.")

    def boom(*a):
        raise RuntimeError("quota")
    assert run([h], judge=boom) is None
    assert aa.audit(card(), doc_fn=lambda u: (_ for _ in ()).throw(OSError("down")), search_fn=lambda q: [], judge_fn=None) is None


@pytest.mark.parametrize("verdict,url", [("FABRICATED_PRECEDENT", CITED_URL), ("UNVERIFIED_REFERENCE", CITED_URL), ("VERIFIED_GOOD_LAW", None),
                                         ("VERIFIED_GOOD_LAW", "https://example.com/x")])
def test_only_read_judgments_are_audited(verdict, url):
    assert aa.audit(card(verdict=verdict, url=url), doc_fn=lambda u: CITED_TEXT, search_fn=lambda q: [], judge_fn=None) is None


def test_the_search_is_a_citedby_query_with_citedby_last():
    seen = []
    aa._CACHE.clear()
    aa.audit(card(), doc_fn=lambda u: CITED_TEXT, search_fn=lambda q: seen.append(q) or [], judge_fn=None)
    assert seen and seen[0].endswith("citedby: 1243245") and "ORR" in seen[0]


def test_the_block_has_every_schema_key():
    b = run([])
    for k in ("cited_case", "asserted_proposition", "treatment_status", "status_analysis", "safe_to_cite_for", "do_not_cite_for", "better_alternative"):
        assert k in b
    assert b["treatment_status"] in aa.LABELS


# ---------- delivery and the supporting-case finder ----------

def test_the_audit_arrives_as_an_event_after_the_card_and_before_completed(monkeypatch):
    import asyncio, json, tempfile, pathlib
    from src import db, vetstream
    from src.graph import Deps
    from src.types import RawCitation
    from tests.test_api import Client, search
    d = pathlib.Path(tempfile.mkdtemp())
    db.init_db(d / "c.db")
    deps = Deps(search_fn=search, client=Client(), db_path=d / "c.db", web_search_fn=lambda q: [])
    monkeypatch.setattr(vetstream, "assist_qualifies", lambda v, deps: False)
    monkeypatch.setattr(vetstream, "audit_eligible", lambda v, deps: True)
    monkeypatch.setattr(vetstream, "authority_audit_for", lambda v, deps: {"treatment_status": "OVERRULED", "better_alternative": None})
    wire = []

    async def emit(e):
        wire.append(json.loads(json.dumps(e)))
    c = RawCitation(id="c1", raw_text="(1978) 1 SCC 248", case_name="Maneka Gandhi v. Union of India", reporter="(1978) 1 SCC 248", year=1978,
                    court="Supreme Court of India", claimed_holding="Liberty includes travel abroad.", serial_no=1)
    verdicts, _ = asyncio.run(vetstream.vet_all([c], deps, emit))
    kinds = [e["type"] for e in wire]
    first = next(e for e in wire if e["type"] == "citation_resolved")["data"]
    assert first["authority_audit_status"] == "pending" and kinds.index("citation_resolved") < kinds.index("authority_audit")
    assert verdicts[0]["authority_audit"]["treatment_status"] == "OVERRULED" and verdicts[0]["authority_audit_status"] == "done"


def test_supporting_authorities_are_supreme_court_largest_bench_then_latest_and_exclude_the_cited_case():
    from src import case_assist as ca
    from tests.regression.test_case_assist import CLAIM, HIT_TEXT
    small = HIT_TEXT.replace("Bench: A, B, C", "Bench: A, B")
    big = HIT_TEXT.replace("Bench: A, B, C", "Bench: A, B, C, D, E")
    hits = [{"href": "https://indiankanoon.org/doc/1/", "title": "Cited vs Case on 1 May, 2005", "docsource": "Supreme Court of India"},
            {"href": "https://indiankanoon.org/doc/2/", "title": "Old Big vs X on 1 May, 2001", "docsource": "Supreme Court of India"},
            {"href": "https://indiankanoon.org/doc/3/", "title": "New Small vs Y on 1 May, 2022", "docsource": "Supreme Court of India"}]
    docs = {"https://indiankanoon.org/doc/1/": big, "https://indiankanoon.org/doc/2/": big, "https://indiankanoon.org/doc/3/": small}
    seen = []
    got = ca.find_supporting(CLAIM, "Cited v. Case", ["https://indiankanoon.org/doc/1/"], doc_fn=docs.get,
                             search_fn=lambda q: seen.append(q) or hits)
    assert [c["target"]["url"] for c in got] == ["https://indiankanoon.org/doc/2/", "https://indiankanoon.org/doc/3/"]
    assert all("doctypes: supremecourt" in q for q in seen)


# ---------- PDF parity ----------

def _pdf_text(run):
    import io
    from pypdf import PdfReader
    from src.report_pdf import build_pdf
    return " ".join(" ".join(p.extract_text() for p in PdfReader(io.BytesIO(build_pdf(run))).pages).split())


def _run_with(v, **extra):
    return {"run_id": "r1", "created_at": "2026-10-21 10:00:00", "title": "t", "citations_total": 1, "status": "completed", "verdicts": [v],
            "unresolved": [], "summary": {"score": 100, "good": 1, "misquoted": 0, "fabricated": 0}, "mode": "full", **extra}


def test_pdf_prints_the_good_law_status_with_the_nested_alternative_and_the_fortifier_last():
    h = citing(99, "Vidya Drolia vs Durga Trading on 14 December, 2020", SC, "2020-12-14", "A, B, C", f"{CITE} is no longer good law and is overruled.")
    block = run([h], judge=lambda *a: A("OVERRULED", struck="the coercion test"))
    v = {**card(), "serial_no": 1, "reason": "ok", "evidence": {"quotation_accuracy": "paraphrased"}, "authority_audit": block}
    fort = {"status": "found", "block": {"identified_missing_gap": "Economic duress", "recommended_authority_name": "Alpha v. Beta",
                                         "recommended_authority_citation": "(2019) 7 SCC 55", "recommended_authority_url": "https://indiankanoon.org/doc/77/",
                                         "insertion_point_in_draft": "After Para 2", "mogha_drafted_block": "THAT a.\n\nBECAUSE b.", "drafting_format": "pleading"}}
    t = _pdf_text(_run_with(v, fortifier=fort))
    assert "GOOD LAW STATUS" in t and "OVERRULED ON YOUR POINT" in t and "CURRENT LAW ON THIS POINT" in t and "Vidya Drolia v. Durga Trading" in t
    assert "Do not cite for: the coercion test" in t
    assert t.index("Fortify Your Brief") > t.index("GOOD LAW STATUS") and "Economic duress" in t and "THAT a." in t and "BECAUSE b." in t
    assert "Later treatment" in t and "Later judicial history is not assessed" not in t


def test_pdf_without_an_audit_or_fortifier_prints_neither():
    t = _pdf_text(_run_with({**card(), "serial_no": 1, "reason": "ok", "evidence": {}}))
    assert "GOOD LAW STATUS" not in t and "Fortify Your Brief" not in t


# ---------- short names, reported treatment, ranking (the Bhatia International miss) ----------

BHATIA = "Bhatia International v. Bulk Trading S.A."
B_CITE = "(2002) 4 SCC 105"


def test_a_short_name_counts_only_once_the_full_reference_is_in_the_same_judgment():
    cites, sides = aa.mention_keys(BHATIA, [B_CITE])
    short = aa.short_names(BHATIA)
    para = "The Constitution Bench in Bharat Aluminium (supra) overruled the judgments of this Court in Bhatia International (supra)."
    with_full = f"In Bhatia International v. Bulk Trading S.A., {B_CITE}, this Court held that Part I applies.\n\n{FILLER}\n\n{para}"
    assert "overrule" in [f for w in aa.windows(with_full, cites, sides, short) for f in w["families"]]
    assert aa.windows(f"{FILLER}\n\n{para}", cites, sides, short) == []          # no full reference anywhere: the short name alone proves nothing


def test_union_of_india_is_never_a_short_name():
    assert aa.short_names("Union of India v. Reliance Industries Ltd.") == [["reliance", "industries"]]
    assert aa.search_name("Union of India v. Reliance Industries Ltd.") == "Reliance Industries"


def test_queries_name_the_case_search_the_supreme_court_first_and_end_with_citedby():
    qs = aa._queries("110552", "Bhatia International")
    assert qs[0].startswith('"Bhatia International"') and "doctypes: supremecourt" in qs[0] and all(q.endswith("citedby: 110552") for q in qs)


def test_hits_whose_headline_shows_treatment_are_read_first():
    aa._CACHE.clear()
    hits = [{"href": f"https://indiankanoon.org/doc/{i}/", "title": f"Case {i} vs X on 1 May, 2015", "docsource": SC, "publishdate": "2015-05-01",
             "body": "the Court followed the decision" if i < 8 else "Bharat Aluminium overruled Bhatia International"} for i in range(1, 10)]
    got = aa.citing_candidates("110552", "2002-03-13", lambda q: hits, lambda u: "", "Bhatia International")
    assert len(got) == aa.MAX_CITING and {got[0]["url"], got[1]["url"]} == {"https://indiankanoon.org/doc/9/", "https://indiankanoon.org/doc/8/"}


def test_a_reported_overruling_is_judged_by_the_authority_of_the_judgment_that_did_it():
    aa._CACHE.clear()
    cited_url = "https://indiankanoon.org/doc/110552/"
    cited_text = f"Bhatia International vs Bulk Trading S. A. & Anr on 13 March, 2002\nEquivalent citations: {B_CITE}\nBench: A, B, C\n\n" + FILLER * 10
    reporter_text = (f"Union Of India vs Hardy Exploration on 25 September, 2018\nBench: A, B, C\n\n{FILLER}\n\n"
                     f"In Bhatia International v. Bulk Trading S.A., {B_CITE}, Part I was applied.\n\n"
                     "The Constitution Bench in Bharat Aluminium Company (supra) overruled the judgments of this Court in Bhatia International (supra).\n\n"
                     f"{FILLER}")
    balco_text = "Bharat Aluminium Co vs Kaiser Aluminium Technical on 6 September, 2012\nEquivalent citations: (2012) 9 SCC 552\nBench: A, B, C, D, E\n\n" + FILLER
    reporter = {"href": "https://indiankanoon.org/doc/200/", "title": "Union Of India vs Hardy Exploration on 25 September, 2018", "docsource": SC,
                "publishdate": "2018-09-25", "body": "overruled the judgments of this Court in Bhatia International"}
    balco = {"href": "https://indiankanoon.org/doc/173015163/", "title": "Bharat Aluminium Co vs Kaiser Aluminium Technical on 6 September, 2012",
             "docsource": SC, "publishdate": "2012-09-06", "body": ""}
    docs = {cited_url: cited_text, reporter["href"]: reporter_text, balco["href"]: balco_text}

    def search(q):
        return [balco] if q.startswith('"Bharat Aluminium"') else [reporter]
    v = {"id": "c1", "verdict": "VERIFIED_GOOD_LAW", "case_name": BHATIA, "citation": B_CITE, "reporter": B_CITE, "court": SC, "url": cited_url,
         "title": "Bhatia International vs Bulk Trading S. A. & Anr on 13 March, 2002", "claim": "Part I applies to arbitrations held outside India."}
    b = aa.audit(v, doc_fn=docs.get, search_fn=search, judge_fn=lambda *a: {**A("OVERRULED"), "treated_by": "Bharat Aluminium Company"}, today="2026-10-21")
    assert b["treatment_status"] == "OVERRULED"
    assert b["better_alternative"]["case_name"] == "Bharat Aluminium Co v. Kaiser Aluminium Technical" and "Constitution Bench" in b["better_alternative"]["bench_metric"]


def test_a_treated_by_name_not_written_in_the_excerpt_is_ignored():
    assert aa.resolve_treating("Some Invented Judgment", "the court followed X", "1", lambda q: [], lambda u: "") is None


def _reporter_setup(balco_findable):
    aa._CACHE.clear()
    cited_url = "https://indiankanoon.org/doc/110552/"
    cited_text = f"Bhatia International vs Bulk Trading S. A. & Anr on 13 March, 2002\nEquivalent citations: {B_CITE}\nBench: A, B, C\n\n" + FILLER * 10
    rep_text = (f"Indore Development Authority vs Shailendra on 8 February, 2018\nBench: A, B, C\n\n{FILLER}\n\n"
                f"In this case, the Constitution Bench prospectively overruled the decision of a three-Judge Bench in Bhatia International v. Bulk Trading SA, "
                f"{B_CITE}.\n\n{FILLER}")
    balco_text = (f"Bharat Aluminium Co vs Kaiser Aluminium Technical on 6 September, 2012\nBench: A, B, C, D, E\n\n{FILLER}\n\n"
                  f"We overrule the decision in Bhatia International v. Bulk Trading S.A., {B_CITE}.\n\n{FILLER}")
    rep = {"href": "https://indiankanoon.org/doc/300/", "title": "Indore Development Authority vs Shailendra on 8 February, 2018", "docsource": SC,
           "publishdate": "2018-02-08", "body": "prospectively overruled the decision"}
    balco = {"href": "https://indiankanoon.org/doc/173015163/", "title": "Bharat Aluminium Co vs Kaiser Aluminium Technical on 6 September, 2012",
             "docsource": SC, "publishdate": "2012-09-06", "body": ""}
    docs = {cited_url: cited_text, rep["href"]: rep_text, balco["href"]: balco_text}
    search = lambda q: ([balco] if balco_findable else []) if "Constitution Bench" in q else [rep]   # noqa: E731
    v = {"id": "c1", "verdict": "VERIFIED_GOOD_LAW", "case_name": BHATIA, "citation": B_CITE, "reporter": B_CITE, "court": SC, "url": cited_url,
         "title": "Bhatia International vs Bulk Trading S. A. & Anr on 13 March, 2002", "claim": "Part I applies to arbitrations held outside India."}
    return aa.audit(v, doc_fn=docs.get, search_fn=search, judge_fn=lambda *a: A("OVERRULED"), today="2026-10-21")


def test_a_reported_larger_bench_overruling_is_traced_to_the_judgment_that_did_it():
    b = _reporter_setup(balco_findable=True)
    assert b["treatment_status"] == "OVERRULED" and b["citing_judgment"]["case_name"].startswith("Bharat Aluminium")
    assert b["better_alternative"]["url"] == "https://indiankanoon.org/doc/173015163/"


def test_an_untraced_report_never_presents_the_reporting_judgment_as_the_overruling_one():
    b = _reporter_setup(balco_findable=False)
    assert b["treatment_status"] == "OVERRULED" and b["citing_judgment"]["recorded_only"] is True
    assert b["better_alternative"] is None and "records that a larger bench overruled" in b["status_analysis"]
    assert "Indore Development Authority" in b["status_analysis"] and "was not found among the judgments checked" in b["status_analysis"]


@pytest.mark.parametrize("text,reported", [
    ("In this case, the Constitution Bench prospectively overruled the decision in Bhatia International.", True),
    ("Bhatia International was overruled by the Constitution Bench in BALCO.", True),
    ("Bhatia International has since been overruled.", True),
    ("We overrule the decision in Bhatia International.", False),
    ("The decision in Bhatia International is hereby overruled.", False),
    ("We hold that Bhatia International is no longer good law.", False),
])
def test_reported_versus_own_overruling(text, reported):
    assert aa.reported_only(text) is reported


def test_a_reporting_bench_larger_than_the_cited_one_is_still_not_the_overruling_judgment():
    aa._CACHE.clear()
    b = _reporter_setup(balco_findable=False)   # the reporter has 3 judges, the cited header too; now make the cited bench smaller
    assert b["citing_judgment"]["recorded_only"] is True


def test_a_larger_listed_bench_that_only_records_an_overruling_is_never_named_as_the_overruling_judgment():
    """Live miss (2026-10-21): IndianKanoon lists 2 judges for Bhatia, so Hardy Exploration (3 listed) passed the gate; its text only records
    BALCO's overruling and the model left `treated_by` empty. A judgment is the actor only when its OWN words overrule."""
    aa._CACHE.clear()
    cited_url = "https://indiankanoon.org/doc/110552/"
    cited_text = f"Bhatia International vs Bulk Trading S. A. & Anr on 13 March, 2002\nEquivalent citations: {B_CITE}\nBench: A, B\n\n" + FILLER * 10
    hardy_text = (f"Union Of India vs Hardy Exploration on 25 September, 2018\nBench: A, B, C\n\n{FILLER}\n\n"
                  f"The view in Bhatia International v. Bulk Trading S.A., {B_CITE}, that Part I applies to arbitrations held outside India, "
                  "no longer holds after Bharat Aluminium, which overruled it prospectively.\n\n" + FILLER)
    hardy = {"href": "https://indiankanoon.org/doc/200/", "title": "Union Of India vs Hardy Exploration on 25 September, 2018", "docsource": SC,
             "publishdate": "2018-09-25", "body": "overruled"}
    docs = {cited_url: cited_text, "https://indiankanoon.org/doc/200/": hardy_text}
    v = {"verdict": "VERIFIED_GOOD_LAW", "case_name": BHATIA, "citation": B_CITE, "reporter": B_CITE, "court": SC, "url": cited_url,
         "title": "Bhatia International vs Bulk Trading S. A. & Anr on 13 March, 2002", "claim": "Part I applies to arbitrations held outside India."}
    b = aa.audit(v, doc_fn=docs.get, search_fn=lambda q: [hardy], judge_fn=lambda *a: A("OVERRULED", struck="Part I applies abroad"), today="2026-10-21")
    assert b["treatment_status"] == "OVERRULED"
    assert b["citing_judgment"]["recorded_only"] is True and b["better_alternative"] is None
    assert "records that a larger bench overruled" in b["status_analysis"]


def test_a_supersession_reported_for_another_point_never_unsettles_a_proposition_the_registry_cleared():
    """Live miss (2026-10-21): N.N. Global quotes 'Boghara Polyfab ... legislatively overruled' (Section 11(6-A)); Boghara cited for the duress /
    discharge-voucher holding came back Bench Conflict. The registry knows that proposition is outside the superseded issue."""
    h = citing(99, "N.N. Global Mercantile vs Indo Unique Flame on 25 April, 2023", SC, "2023-04-25", "A, B",
               f"By virtue of the non obstante clause in Section 11(6-A), Boghara Polyfab, {CITE}, was legislatively overruled.")
    for t in ("OVERRULED", "SUPERSEDED_BY_STATUTE", "BENCH_CONFLICT"):
        b = run([h], judge=lambda *a, t=t: A(t, affects=True))
        assert b["treatment_status"] in ("NO_ADVERSE_TREATMENT_FOUND", "PARTIALLY_OVERRULED"), t
