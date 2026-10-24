"""Self-healing lookup: court portals and digests before 'Fabricated', the alias cache, bare citations, noise, wording."""
import json
import re
from pathlib import Path

import pytest

from src import db, fallback
from src.extractor import scrub_noise
from src.graph import Deps, check_existence, vet_citation
from src.types import RawCitation
from src.verifier import tests_proposition as asserts_a_holding   # (not a test: keep pytest from collecting it)

NHAI = "National Highways Authority of India v. Ashoka Buildcon Ltd."
OPEN_CITE = "(2017) 10 SCC 1"
PORTAL_URL = "https://main.sci.gov.in/supremecourt/2012/35071/35071_2012_Judgement_24-Aug-2017.pdf"


def cit(name="K.S. Puttaswamy v. Union of India", reporter=OPEN_CITE, claim="The Supreme Court held that privacy is a "
        "fundamental right.", **kw) -> RawCitation:
    return RawCitation(id="c1", raw_text=f"{name}, {reporter}" if name else reporter, case_name=name, reporter=reporter,
                       year=2017, court=None, claimed_holding=claim, serial_no=1, **kw)


from tests._fakes import accusing  # noqa: E402


class IK:
    """IndianKanoon stand-in: empty unless the query is a title: re-query it knows."""
    def __init__(self, titles=None):
        self.titles, self.queries = titles or {}, []

    def __call__(self, q):
        self.queries.append(q)
        for key, hit in self.titles.items():
            if key in q:
                return [hit]
        return []


class Web:
    def __init__(self, *results):
        self.results, self.queries = list(results), []

    def __call__(self, q):
        self.queries.append(q)
        return self.results


class LLM:
    def __init__(self, supported=True):
        self.j, self.calls, self.models = {"holding_supported": supported, "confidence": 0.9, "notes": "n", "actual_holding": "The judgment holds x."}, 0, self

    def generate_content(self, **kw):
        self.calls += 1
        return type("R", (), {"text": json.dumps(self.j if self.j["holding_supported"] else accusing(kw["contents"], self.j))})()


def deps(tmp_path, ik=None, web=None, llm=None, doc="The Court held privacy is a fundamental right. " * 60):
    tmp_path.mkdir(parents=True, exist_ok=True)
    db.init_db(tmp_path / "t.db")
    return Deps(search_fn=ik or IK(), client=llm or LLM(), db_path=tmp_path / "t.db", web_search_fn=web,
                doc_fn=lambda url: doc)


def web_hit(url, title, body=""):
    return {"href": url, "title": title, "body": body}


# ---- queries ----

def test_named_and_naked_queries_follow_the_spec():
    q = fallback.build_query("A v. B", "(2017) 10 SCC 1")
    assert q == '"A v. B" "(2017) 10 SCC 1" site:indiankanoon.org OR site:sci.gov.in OR site:livelaw.in OR site:scconline.com'
    naked = fallback.build_query("", "(2017) 10 SCC 1")
    assert naked == '"(2017) 10 SCC 1" ("Supreme Court" OR "High Court" OR "SCC") site:indiankanoon.org OR site:sci.gov.in OR site:livelaw.in'


def test_domains_are_classified():
    assert fallback.classify("https://indiankanoon.org/doc/1/") == "KANOON"
    assert fallback.classify("https://main.sci.gov.in/x.pdf") == "OFFICIAL"
    assert fallback.classify("https://delhihighcourt.nic.in/a") == "OFFICIAL"
    assert fallback.classify("https://www.livelaw.in/top-stories/x") == "TRUSTED"
    assert fallback.classify("https://random-blog.example/post") == "OTHER"


# ---- the loop ----

def test_kanoon_doc_link_from_the_web_is_fetched_and_verified(tmp_path):
    web = Web(web_hit("https://indiankanoon.org/doc/91938676/", "Justice K.S. Puttaswamy vs Union Of India on 24 August, 2017",
                      "(2017) 10 SCC 1 privacy"))
    llm = LLM()
    kind, v, _ = vet_citation(cit(), deps(tmp_path, web=web, llm=llm))
    assert kind == "verdict" and v["status"] == "VERIFIED_GOOD_LAW" and v["canonical_url"].endswith("/91938676/")
    assert llm.calls == 1                                   # full text found: the proposition is checked


def test_official_portal_title_is_requeried_on_kanoon(tmp_path):
    ik = IK({'title: "Justice K.S. Puttaswamy vs Union Of India"': {
        "href": "https://indiankanoon.org/doc/777/", "title": "Justice K.S. Puttaswamy vs Union Of India on 24 August, 2017", "body": "x"}})
    web = Web(web_hit(PORTAL_URL, "Justice K.S. Puttaswamy vs Union Of India - Supreme Court of India", "(2017) 10 SCC 1"))
    kind, v, _ = vet_citation(cit(), deps(tmp_path, ik=ik, web=web))
    assert kind == "verdict" and v["status"] == "VERIFIED_GOOD_LAW" and v["canonical_url"].endswith("/777/")
    assert any(q.startswith('title: "') for q in ik.queries)


def test_court_portal_only_is_a_semi_verified_record_with_the_link_and_note(tmp_path):
    web = Web(web_hit(PORTAL_URL, "K.S. Puttaswamy v. Union of India - Supreme Court of India", "(2017) 10 SCC 1"))
    llm = LLM()
    kind, v, _ = vet_citation(cit(), deps(tmp_path, web=web, llm=llm))
    assert kind == "verdict" and v["status"] == "UNVERIFIED_REFERENCE" and v["canonical_url"] == PORTAL_URL
    assert "official court record" in v["discrepancy_notes"] and llm.calls == 0


def test_a_blog_only_is_an_unverified_reference(tmp_path):
    web = Web(web_hit("https://random-blog.example/privacy", "K.S. Puttaswamy v. Union of India (2017) 10 SCC 1 explained"))
    kind, v, _ = vet_citation(cit(), deps(tmp_path, web=web))
    assert kind == "verdict" and v["status"] == "UNVERIFIED_REFERENCE"
    assert "random-blog.example" in v["discrepancy_notes"] and "not an official court record" in v["discrepancy_notes"]
    assert "could not be retrieved" in v["discrepancy_notes"] and "claim was not compared" in v["discrepancy_notes"]


def test_an_unrelated_page_cannot_make_a_fake_case_authentic(tmp_path):
    fake = cit(name="Quasar Traders v. Union of India", reporter="(2011) 999 SCC 1", claim="Quasar held that x was valid law.")
    web = Web(web_hit(PORTAL_URL, "Some Other Matter v. State - Supreme Court of India", "(2013) 4 SCC 1"))
    kind, v, _ = vet_citation(fake, deps(tmp_path, web=web))
    assert kind == "verdict" and v["status"] == "FABRICATED_PRECEDENT"      # open citation, nothing anywhere


def test_vendor_citation_with_no_evidence_anywhere_is_fabricated(tmp_path):
    vendor = cit(name="National Freight Corridors Ltd. v. Union of India", reporter="2024 SCC OnLine Del 9911",
                 claim="The respondents cannot rely on the purported decision.")
    web = Web()
    kind, v, _ = vet_citation(vendor, deps(tmp_path, web=web))
    assert kind == "verdict" and v["status"] == "FABRICATED_PRECEDENT" and web.queries     # the web check really ran


def test_no_web_search_injected_in_tests_means_the_old_behaviour(tmp_path):
    kind, v, _ = vet_citation(cit(), deps(tmp_path))                       # search_fn set, web_search_fn None
    assert v["status"] == "FABRICATED_PRECEDENT"


def test_naked_citation_must_appear_literally(tmp_path):
    naked = cit(name="", reporter=OPEN_CITE, claim="Privacy is a fundamental right.")
    ok = Web(web_hit(PORTAL_URL, "Puttaswamy judgment (2017) 10 SCC 1 - Supreme Court of India", "reported at (2017) 10 SCC 1"))
    assert vet_citation(naked, deps(tmp_path / "one", web=ok))[1]["status"] == "UNVERIFIED_REFERENCE"
    mention = Web(web_hit(PORTAL_URL, "Some other judgment - Supreme Court of India", "relying on (2017) 10 SCC 1 the Court"))
    assert vet_citation(naked, deps(tmp_path / "three", web=mention))[1]["status"] == "UNVERIFIED_REFERENCE"
    nope = Web(web_hit(PORTAL_URL, "Another judgment - Supreme Court of India", "(2013) 4 SCC 1"))
    assert vet_citation(naked, deps(tmp_path / "two", web=nope))[1]["status"] == "FABRICATED_PRECEDENT"


def test_existence_only_sees_the_unindexed_authority_too(tmp_path):
    web = Web(web_hit(PORTAL_URL, "K.S. Puttaswamy v. Union of India - Supreme Court of India", "(2017) 10 SCC 1"))
    kind, payload = check_existence(cit(), deps(tmp_path, web=web))
    assert kind == "exists" and payload["status"] == "UNVERIFIED_REFERENCE" and payload["canonical_url"] == PORTAL_URL


# ---- alias cache ----

def test_a_resolved_citation_is_remembered_and_skips_search(tmp_path):
    d = deps(tmp_path, web=Web(web_hit(PORTAL_URL, "K.S. Puttaswamy v. Union of India - Supreme Court of India", "(2017) 10 SCC 1")))
    assert vet_citation(cit(), d)[1]["status"] == "UNVERIFIED_REFERENCE"
    again = deps(tmp_path, ik=IK(), web=Web())           # fresh search seams that would find nothing
    kind, v, _ = vet_citation(cit(), again)
    assert v["status"] == "UNVERIFIED_REFERENCE" and v["source"] == "CACHE"
    assert not [q for q in again.web_search_fn.queries if "site:indiankanoon.org OR" in q]   # the lead saves the web fallback ...
    assert again.search_fn.queries                       # ... but never the IndianKanoon waterfall


def test_alias_expiry_and_fabricated_is_never_stored(tmp_path):
    p = tmp_path / "a.db"
    db.init_db(p)
    db.put_alias("(2017) 10 SCC 1", "KANOON", kanoon_doc_id="5", source_url="u", title="t", db_path=p)
    db.put_alias("(2011) 5 SCC 5", "UNVERIFIED", source_url="blog", db_path=p)
    db.put_alias("(2011) 6 SCC 6", "FABRICATED", db_path=p)                    # refused
    assert db.get_alias("(2017) 10 SCC 1", p)["kanoon_doc_id"] == "5" and db.get_alias("(2011) 6 SCC 6", p) is None
    conn = db.get_connection(p)
    with conn:
        conn.execute("UPDATE citation_aliases SET created_at = datetime('now', '-8 days')")
    conn.close()
    assert db.get_alias("(2011) 5 SCC 5", p) is None                           # unverified lasts 7 days
    assert db.get_alias("(2017) 10 SCC 1", p) is not None                      # a Kanoon hit never expires


# ---- bare citations vs quotes ----

@pytest.mark.parametrize("claim,expected", [
    ("See K.S. Puttaswamy v. Union of India, (2017) 10 SCC 1.", False),
    ("Refer to K.S. Puttaswamy v. Union of India (2017) 10 SCC 1 at para 5.", False),
    ("", False),
    ("In Puttaswamy the Court observed that privacy is a fundamental right.", True),
    ("Privacy is described as “a fundamental right”.", True),
    ("The police may refuse to register an FIR.", True),
])
def test_only_quoted_or_attributed_text_is_tested(claim, expected):
    assert asserts_a_holding(cit(claim=claim)) is expected


def test_a_bare_citation_is_verified_without_the_model_and_never_misquoted(tmp_path):
    web = Web(web_hit("https://indiankanoon.org/doc/91938676/", "Justice K.S. Puttaswamy vs Union Of India on 24 August, 2017", "(2017) 10 SCC 1"))
    llm = LLM(supported=False)                                                  # would say Misquoted if asked
    kind, v, _ = vet_citation(cit(claim="See K.S. Puttaswamy v. Union of India, (2017) 10 SCC 1."), deps(tmp_path, web=web, llm=llm))
    assert v["status"] == "VERIFIED_GOOD_LAW" and llm.calls == 0 and "not tested" in v["discrepancy_notes"]


def test_a_human_recheck_always_tests_the_proposition(tmp_path):
    web = Web(web_hit("https://indiankanoon.org/doc/91938676/", "Justice K.S. Puttaswamy vs Union Of India on 24 August, 2017", "(2017) 10 SCC 1"))
    llm = LLM(supported=False)
    kind, v, _ = vet_citation(cit(claim="See Puttaswamy: privacy is never a fundamental right."), deps(tmp_path, web=web, llm=llm), fresh=True)
    assert v["status"] == "MISQUOTED_JUDGMENT" and llm.calls == 1


# ---- noise ----

def test_headings_and_defined_terms_are_not_citations():
    for junk in ("MoRTH", "Arbitral Tribunal", "Conditions Precedent"):
        assert scrub_noise(cit(name=junk, reporter=None)) is None
    assert scrub_noise(cit(name="Arbitral Tribunal", reporter=OPEN_CITE))["case_name"] == ""   # keep the citation, drop the junk name
    assert scrub_noise(cit(name="A v. B", reporter=None)) is not None


# ---- wording and palette ----

def test_no_user_facing_text_says_canonical():
    root = Path(__file__).resolve().parent.parent
    hits = []
    for path in [*root.glob("citesafe-web/src/**/*.ts*"), root / "src" / "report_pdf.py", root / "src" / "content.py",
                 root / "src" / "analysis.py", root / "src" / "vetstream.py"]:
        for n, line in enumerate(path.read_text().splitlines(), 1):
            if re.search(r"canonical", line, re.I) and not re.search(r"canonical_(url|title)|\bcanonical_url\b", line):
                hits.append(f"{path.name}:{n}: {line.strip()}")
    assert hits == []


def test_pdf_header_says_case_name_and_new_statuses_render():
    from src.report_pdf import build_pdf
    verdicts = [{"id": "a", "verdict": "UNVERIFIED_REFERENCE", "citation": "(2017) 10 SCC 1", "case_name": "A v. B", "title": "A v. B",
                 "claim": "x", "reason": fallback.OFFICIAL_NOTE, "url": PORTAL_URL, "court": "main.sci.gov.in", "serial_no": 1,
                 "actual_holding": None},
                {"id": "b", "verdict": "UNVERIFIED_REFERENCE", "citation": "(2011) 5 SCC 5", "case_name": "C v. D", "title": "C v. D",
                 "claim": "x", "reason": fallback.UNVERIFIED_NOTE, "url": "https://blog.example/x", "court": "blog.example",
                 "serial_no": 2, "actual_holding": None}]
    run = {"run_id": "r1", "created_at": "2026-10-03 10:00:00", "title": "t", "citations_total": 2, "status": "completed",
           "verdicts": verdicts, "unresolved": [], "summary": {"score": 75, "good": 1, "authentic": 1, "unverified": 1,
                                                                  "misquoted": 0, "fabricated": 0}, "mode": "full"}
    pdf = build_pdf(run)
    assert pdf[:4] == b"%PDF"


def test_score_weights_match_the_frontend():
    from src.graph import SCORE_WEIGHTS
    ts = (Path(__file__).resolve().parent.parent / "citesafe-web/src/lib/score.ts").read_text()
    for kind, w in SCORE_WEIGHTS.items():
        assert re.search(rf"{kind}:\s*{w:g}\b", ts), kind


class _Resp:
    def __init__(self, payload): self.payload = payload
    def __enter__(self): return self
    def __exit__(self, *a): return False
    def read(self): return json.dumps(self.payload).encode()


def test_serper_request_and_mapping(monkeypatch):
    from src import retriever
    monkeypatch.setattr(retriever.config, "secret", lambda name: "sekrit" if name == "SERPER_API_KEY" else None)
    monkeypatch.setattr(retriever, "_pace", lambda: None)
    seen = {}

    def fake_open(req, **kw):
        seen["req"] = req
        return _Resp({"organic": [{"link": "https://main.sci.gov.in/x", "title": "T", "snippet": "S"}]})

    monkeypatch.setattr(retriever.urllib.request, "urlopen", fake_open)
    out = retriever.execute_search_fallback('"A v. B" site:sci.gov.in', num_results=5)
    req = seen["req"]
    assert out == [{"href": "https://main.sci.gov.in/x", "title": "T", "body": "S"}]
    assert req.full_url == "https://google.serper.dev/search" and req.get_method() == "POST"
    assert req.headers["X-api-key"] == "sekrit" and json.loads(req.data) == {"q": '"A v. B" site:sci.gov.in', "num": 5}
    assert "sekrit" not in req.full_url


def test_without_a_key_the_fallback_is_off_and_makes_no_request(monkeypatch):
    from src import retriever
    monkeypatch.setattr(retriever.config, "secret", lambda name: None)

    def boom(*a, **k):
        raise AssertionError("network used without a key")

    monkeypatch.setattr(retriever.urllib.request, "urlopen", boom)
    assert retriever.execute_search_fallback("anything") == [] and retriever.web_search("x") == []


def test_serper_outage_is_search_unavailable_and_never_leaks_the_key(monkeypatch):
    from src import retriever
    monkeypatch.setattr(retriever.config, "secret", lambda name: "sekrit" if name == "SERPER_API_KEY" else None)
    monkeypatch.setattr(retriever, "_pace", lambda: None)
    monkeypatch.setattr(retriever.time, "sleep", lambda s: None)

    def down(req, **kw):
        raise retriever.urllib.error.URLError("connection failed for key sekrit")

    monkeypatch.setattr(retriever.urllib.request, "urlopen", down)
    with pytest.raises(retriever.SearchUnavailable) as e:
        retriever.execute_search_fallback("q")
    assert "sekrit" not in str(e.value)


# ---- quotation vs proposition ----

class Prompts:
    def __init__(self, supported=True):
        self.prompts, self.models, self.supported = [], self, supported

    def generate_content(self, **kw):
        self.prompts.append(kw["contents"])
        reply = {"holding_supported": self.supported, "confidence": 0.9, "notes": "n", "actual_holding": "The judgment holds x."}
        return type("R", (), {"text": json.dumps(reply if self.supported else accusing(kw["contents"], reply))})()


JUDGMENT = ("The jurisdiction of the court under Section 34 is limited. The court must act fairly and reasonably "
            "and may interfere only on the grounds of patent illegality. ") * 40


def retrieved(text=JUDGMENT):
    return {"found": True, "canonical_url": "https://indiankanoon.org/doc/1/", "canonical_title": "Associate Builders vs DDA",
            "snippet": text, "query_used": "q", "relaxed": False, "hit_count": 1, "docsource": None,
            "match_basis": "CITATION", "citation_confirmed": True}


def associate(claim):
    return RawCitation(id="a", raw_text="Associate Builders (2015) 3 SCC 49", case_name="Associate Builders v. Delhi Development Authority",
                       reporter="(2015) 3 SCC 49", year=2015, court=None, claimed_holding=claim, serial_no=1)


def test_a_proposition_is_judged_on_the_subject_not_the_lawyers_framing():
    from src.verifier import verify_citation
    llm = Prompts()
    claim = "The legal principle governing section 34 review was reaffirmed in Associate Builders (2015) 3 SCC 49."
    v = verify_citation(associate(claim), retrieved(), llm)
    p = llm.prompts[0]
    assert v["status"] == "VERIFIED_GOOD_LAW"
    assert "does NOT have to repeat" in p and "Ignore that framing" in p and "was reaffirmed" in p
    assert "word-for-word" not in p and "verbatim" not in p.split("Answer:")[0]


def test_quoted_words_present_in_the_judgment_need_only_the_stance_check_and_survive_quote_styles():
    from src.verifier import verify_citation
    llm = Prompts(supported=False)                                          # would say Misquoted if consulted
    claim = "The court held that it “must act fairly and reasonably” in such matters."
    v = verify_citation(associate(claim), retrieved(), llm)
    assert v["status"] == "VERIFIED_GOOD_LAW" and "appear in the judgment" in v["discrepancy_notes"]
    assert len(llm.prompts) == 1 and llm.prompts[0].startswith("STANCE OF THE COURT")   # no judge; an unreadable stance reply falls back
    straight = 'The court said "may interfere only on the grounds of patent illegality" clearly.'
    assert verify_citation(associate(straight), retrieved(), Prompts(supported=False))["status"] == "VERIFIED_GOOD_LAW"


def test_an_ellipsis_splits_a_quotation_into_checkable_parts():
    from src.verifier import quoted_spans
    spans = quoted_spans("It said “the court must act fairly ... only on the grounds of patent illegality”.")
    assert spans == ["the court must act fairly", "only on the grounds of patent illegality"]


def test_altered_quote_reaches_the_model_with_only_the_missing_words():
    from src.verifier import verify_citation
    llm = Prompts(supported=False)
    claim = 'The court held "the court may never interfere in any arbitral award whatsoever" in this case.'
    v = verify_citation(associate(claim), retrieved(), llm)
    assert v["status"] == "MISQUOTED_JUDGMENT" and len(llm.prompts) == 1
    assert "QUOTED WORDS NOT FOUND VERBATIM: <<<the court may never interfere" in llm.prompts[0]


def test_a_snippet_is_never_proof_that_a_quote_is_absent():
    from src.verifier import verify_citation
    llm = Prompts(supported=True)
    claim = 'The court held "the court may never interfere in any arbitral award whatsoever" in this case.'
    v = verify_citation(associate(claim), retrieved("Short search snippet."), llm)
    assert len(llm.prompts) == 1 and v["status"] == "VERIFIED_GOOD_LAW"


# ---- same-parties disambiguation ----

def test_a_decision_after_the_cited_year_ranks_behind_an_earlier_one():
    from src.retriever import decision_rank
    older = decision_rank("Commissioner Of Income Tax vs Sunbeam Auto Ltd on 14 September, 2009", 2011)
    later = decision_rank("Commissioner Of Income Tax vs Sunbeam Auto Ltd on 8 March, 2012", 2011)
    assert older < later
    assert decision_rank("X vs Y on 1 January, 2011", 2011) < older                      # same year beats 2009
    assert decision_rank("X vs Y", 2011) < later                                       # undated beats a later order


def test_retrieval_picks_the_2009_judgment_over_the_2012_order_for_a_2011_citation():
    from src.retriever import retrieve_canonical
    hits = [{"href": "https://indiankanoon.org/doc/2012/", "title": "Commissioner Of Income Tax vs Sunbeam Auto Ltd on 8 March, 2012", "body": "10B"},
            {"href": "https://indiankanoon.org/doc/2009/", "title": "Commissioner Of Income Tax vs Sunbeam Auto Ltd on 14 September, 2009", "body": "x"}]
    r = retrieve_canonical("CIT v. Sunbeam Auto Ltd", "(2011) 332 ITR 167", lambda q: hits, year=2011)
    assert r["canonical_url"].endswith("/2009/")


def test_a_sibling_order_whose_header_names_another_citation_is_skipped(tmp_path):
    hits = [{"href": "https://indiankanoon.org/doc/2012/", "title": "Commissioner Of Income Tax vs Sunbeam Auto Ltd on 8 March, 2010", "body": "x"},
            {"href": "https://indiankanoon.org/doc/2009/", "title": "Commissioner Of Income Tax vs Sunbeam Auto Ltd on 14 September, 2009", "body": "x"}]
    docs = {"https://indiankanoon.org/doc/2012/": "Equivalent citations: (2012) 99 ITR 1\n" + "x " * 2500,
            "https://indiankanoon.org/doc/2009/": "Equivalent citations: (2011) 332 ITR 167\n" + "y " * 2500}
    d = deps(tmp_path)
    d.search_fn = lambda q: hits
    d.doc_fn = lambda url: docs[url]
    c = {**cit(name="CIT v. Sunbeam Auto Ltd", reporter="(2011) 332 ITR 167", claim="The court held that Section 10B is available."),
         "year": 2011}
    kind, payload, _ = vet_citation(c, d)
    assert payload["canonical_url"].endswith("/2009/") and payload["citation_confirmed"] is True


def test_a_page_that_only_mentions_the_case_does_not_rename_it(tmp_path):
    web = Web(web_hit("https://indiankanoon.org/doc/156475119/", "Income Tax Appellate Tribunal - Delhi",
                      "In the case of CIT v. K.S. Puttaswamy v. Union of India (2017) 10 SCC 1 the court held"))
    kind, v, _ = vet_citation(cit(), deps(tmp_path, web=web))
    assert v["status"] == "UNVERIFIED_REFERENCE" and v["canonical_title"] == "K.S. Puttaswamy v. Union of India"
    assert "Referred to in \u201cIncome Tax Appellate Tribunal - Delhi\u201d on IndianKanoon" in v["discrepancy_notes"]
    assert "could not be retrieved" in v["discrepancy_notes"] and "non-official" not in v["discrepancy_notes"]
