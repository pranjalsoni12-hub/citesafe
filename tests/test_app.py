import json
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from src import db, evals, retriever
from src.extractor import extract_citations
from src.resilience import APIUnavailable
from src.retriever import SearchUnavailable
from src.ui_helpers import (
    DEFAULT_COST, FREE_UNLOCKED_CARDS, SAMPLES, STATUS_META, card_html, cost_model, counts_html,
    gauge_svg, legend_html, logo_html, sort_findings,
)

APP_PATH = Path(__file__).resolve().parent.parent / "app.py"


def cit(i, name="A v. B", raw="(2010) 5 SCC 100", hold="held X"):
    return {"id": f"c{i}", "raw_text": raw, "case_name": name, "reporter": raw, "year": 2010,
            "court": None, "claimed_holding": hold}


def res(i, status, conf=0.9, url=None, notes="n", quote=None, text="t", holding=None):
    return {"citation_id": f"c{i}", "status": status, "confidence": conf, "canonical_title": "T",
            "canonical_url": url, "retrieved_text": text, "discrepancy_notes": notes,
            "evidence_quote": quote, "actual_holding": holding, "source": "LIVE_SCRAPE"}


# ---------- pure helpers ----------

def test_sort_findings_is_most_serious_first_then_document_order():
    ex = [cit(i) for i in range(1, 5)]
    ver = [res(1, "VERIFIED_GOOD_LAW"), res(2, "MISQUOTED_JUDGMENT"),
           res(3, "FABRICATED_PRECEDENT"), res(4, "MISQUOTED_JUDGMENT")]
    order = [(f["result"]["status"], f["citation"]["id"]) for f in sort_findings(ex, ver)]
    assert order == [("FABRICATED_PRECEDENT", "c3"), ("MISQUOTED_JUDGMENT", "c2"),
                     ("MISQUOTED_JUDGMENT", "c4"), ("VERIFIED_GOOD_LAW", "c1")]
    same = sort_findings([cit(1), cit(2)], [res(2, "VERIFIED_GOOD_LAW"), res(1, "VERIFIED_GOOD_LAW")])
    assert [f["citation"]["id"] for f in same] == ["c1", "c2"]


def test_card_html_escapes_user_content():
    c = cit(1, name="<script>alert(1)</script> v. B", hold='"><img src=x onerror=alert(1)>')
    f = sort_findings([c], [res(1, "VERIFIED_GOOD_LAW", notes="<b>bold</b>", quote="<i>q</i>")])[0]
    out = card_html(f, locked=False, open_=True)
    assert "<script>" not in out and "<img" not in out and "<b>bold</b>" not in out
    assert "&lt;script&gt;" in out and " open" in out


def test_card_html_only_links_indiankanoon_docs():
    good = sort_findings([cit(1)], [res(1, "VERIFIED_GOOD_LAW", url="https://indiankanoon.org/doc/12/")])[0]
    bad = sort_findings([cit(1)], [res(1, "VERIFIED_GOOD_LAW", url='javascript:alert(1)')])[0]
    assert 'href="https://indiankanoon.org/doc/12/"' in card_html(good, locked=False, open_=False)
    assert "javascript" not in card_html(bad, locked=False, open_=False)


def test_locked_card_hides_details_but_shows_status():
    f = sort_findings([cit(1, hold="secret proposition")],
                      [res(1, "FABRICATED_PRECEDENT", notes="secret finding")])[0]
    out = card_html(f, locked=True, open_=False)
    assert "cs-locked" in out and "PRO PREVIEW" in out and "Fabricated Precedent" in out
    assert "secret" not in out


def test_gauge_and_logo_fallback(tmp_path):
    assert "100" in gauge_svg(100) and "0" in gauge_svg(-5)
    assert "#8B1E1E" in gauge_svg(10) and "#1E5E3A" in gauge_svg(95) and "#A25700" in gauge_svg(60)
    assert "Cite<b>Safe</b>" in logo_html(tmp_path / "missing.svg")
    svg = tmp_path / "l.svg"
    svg.write_text('<svg width="2000" height="2000" viewBox="0 0 1500 1500"></svg>')
    assert "data:image/svg+xml;base64," in logo_html(svg)


def test_status_meta_is_exactly_the_three_verdicts():
    assert set(STATUS_META) == {"VERIFIED_GOOD_LAW", "MISQUOTED_JUDGMENT", "FABRICATED_PRECEDENT"}
    assert [STATUS_META[k]["label"] for k in sorted(STATUS_META, key=lambda k: STATUS_META[k]["rank"])] == [
        "Fabricated Precedent", "Misquoted Judgment", "Verified Good Law"]
    assert {STATUS_META[k]["cls"] for k in STATUS_META} == {"red", "orange", "green"}


def test_cost_model_sanity():
    m = cost_model(DEFAULT_COST)
    assert m["citations"] == 6000
    assert m["naive"] > m["citesafe_free_tier"] >= 0
    assert m["cs_search_calls"] < m["naive_search_calls"]
    assert m["fits_free_tier"] and m["citesafe_free_tier"] == 0
    heavy = cost_model({**DEFAULT_COST, "briefs_per_month": 100000})
    assert not heavy["fits_free_tier"] and heavy["citesafe_free_tier"] > 0
    assert cost_model({**DEFAULT_COST, "briefs_per_month": 0})["savings_pct"] == 0.0


def test_samples_extract_expected_citation_counts():
    counts = {k: len(extract_citations(v)) for k, v in SAMPLES.items()}
    assert counts == {"Commercial Appeal": 4, "Fake Citation Demo": 5, "Overruled Tax Matter": 3}


# ---------- Streamlit app (AppTest, fully offline) ----------

ADMIN_URL_KEY = "citesafe_admin_2026"
HIT = {"href": "https://indiankanoon.org/doc/1031794/", "title": "Maneka Gandhi vs Union Of India",
       "body": "Personal liberty includes travel."}


from tests._fakes import accusing  # noqa: E402


class Client:
    supported = True

    def __init__(self):
        self.models = self

    def generate_content(self, **kw):
        if kw["contents"].startswith("Extract every"):  # citation-extraction fallback
            return type("R", (), {"text": "[]"})()
        j = {"holding_supported": self.supported, "confidence": 0.95, "notes": "ok",
             "supporting_quote": "", "actual_holding": "The Court held liberty includes travel abroad."}
        if not self.supported:
            j = accusing(kw["contents"], j)
        return type("R", (), {"text": json.dumps(j)})()


def search(q):
    return [HIT] if "Maneka" in q else []


class MismatchClient(Client):
    supported = False


def make_app(tmp_path, client=True, search_fn=None, admin=False):
    at = AppTest.from_file(str(APP_PATH), default_timeout=30)
    at.session_state["test_deps"] = {
        "client": (Client() if client is True else client) or None, "search_fn": search_fn or search,
        "db_path": tmp_path / "app.db", "throttle": 0.0}
    if admin:
        at.query_params["dev"] = ADMIN_URL_KEY
    return at.run()


def open_page(at, name):
    return at.switch_page(f"views/{name}.py").run()


def audit_app(tmp_path, **kw):
    return open_page(make_app(tmp_path, **kw), "vet")


def lab_app(tmp_path, section=None, **kw):
    at = open_page(make_app(tmp_path, admin=True, **kw), "lab")
    if section:
        at.radio(key="lab_section").set_value(section).run()
    return at


def markdown_blob(at):
    return "\n".join(m.value for m in at.markdown)


def click(at, label):
    return next(b for b in at.button if b.label == label).click().run()


def test_sample_loads_and_audit_orders_cards_and_all_five_are_unlocked(tmp_path):
    at = audit_app(tmp_path, client=MismatchClient())  # Maneka resolves but its claim is judged unsupported
    at.selectbox(key="sample_choice").select("Fake Citation Demo").run()
    assert "Maneka Gandhi" in at.text_area(key="brief").value
    click(at, "Audit Brief")
    assert not at.exception
    blob = markdown_blob(at)
    assert FREE_UNLOCKED_CARDS == 5
    assert blob.count("<details class=\"cs-card cs-verdict-") == 5 and blob.count(" open>") >= 5
    assert blob.count('class="cs-card cs-locked') == 0  # 5 citations, all within the free limit
    assert not any(b.label == "Unlock full report" for b in at.button)
    assert blob.index("Fabricated Precedent") < blob.index("Misquoted Judgment")
    assert "Ratio Misalignment" not in blob
    assert STATUS_META["MISQUOTED_JUDGMENT"]["explain"] in blob
    # Misquoted card: side-by-side claim vs substantive holding + reasoning + source text
    assert "Claimed in Brief" in blob and "Substantive Holding" in blob
    assert "Personal liberty under Article 21 includes" in blob
    assert "The Court held liberty includes travel abroad." in blob
    assert "Reasoning:" in blob and "Source text from IndianKanoon" in blob
    assert "Personal liberty includes travel." in blob
    assert STATUS_META["FABRICATED_PRECEDENT"]["explain"] in blob
    assert "Citation Integrity" in blob


def test_cards_beyond_the_fifth_are_locked_previews(tmp_path):
    gold = evals.load_gold()[:7]
    brief = ".\n\n".join(evals.brief_for(r) for r in gold) + "."
    assert len(extract_citations(brief)) == 7
    at = audit_app(tmp_path)
    at.text_area(key="brief").set_value(brief).run()
    click(at, "Audit Brief")
    assert not at.exception
    blob = markdown_blob(at)
    assert blob.count("<details class=\"cs-card cs-verdict-") == FREE_UNLOCKED_CARDS
    assert blob.count('class="cs-card cs-locked') == 7 - FREE_UNLOCKED_CARDS
    assert blob.count("PRO PREVIEW") == 2
    click(at, "Unlock full report")
    assert any("not enabled in this MVP" in i.value for i in at.info)


def test_audit_without_citations_shows_message(tmp_path):
    at = audit_app(tmp_path)
    at.text_area(key="brief").set_value("Nothing to cite here.").run()
    click(at, "Audit Brief")
    assert "No citations were detected" in markdown_blob(at)


def test_upload_fills_editable_text_area(tmp_path):
    at = audit_app(tmp_path)
    at.file_uploader(key="brief_file").upload("brief.txt", b"Ram v. State, (2010) 5 SCC 100 held X.", "text/plain").run()
    assert not at.exception
    assert at.text_area(key="brief").value == "Ram v. State, (2010) 5 SCC 100 held X."
    assert any("Loaded brief.txt" in c.value for c in at.caption)
    at.text_area(key="brief").set_value("edited by the user").run()  # stays editable
    assert at.text_area(key="brief").value == "edited by the user"
    at.run()  # a plain rerun must not re-apply the upload over the user's edit
    assert at.text_area(key="brief").value == "edited by the user"


def test_bad_upload_shows_error_and_keeps_text(tmp_path):
    at = audit_app(tmp_path)
    at.text_area(key="brief").set_value("keep me").run()
    at.file_uploader(key="brief_file").upload("bad.pdf", b"not a pdf", "application/pdf").run()
    assert at.text_area(key="brief").value == "keep me"
    assert any("Could not read this PDF" in e.value for e in at.error)


def test_connection_indicators_for_indiankanoon_and_gemini(tmp_path, monkeypatch):
    assert "IndianKanoon: DuckDuckGo mode" in markdown_blob(audit_app(tmp_path))
    monkeypatch.setattr(retriever, "get_ik_token", lambda: "zq9-secret-value")
    blob = markdown_blob(audit_app(tmp_path))
    assert "IndianKanoon connected" in blob and "Gemini connected" in blob
    retriever._ik_errored = True
    blob = markdown_blob(audit_app(tmp_path))
    assert "IndianKanoon: fallback mode" in blob and "zq9-secret-value" not in blob
    assert "AI model: no key" in markdown_blob(audit_app(tmp_path, client=None))


def test_legend_and_no_review_language_anywhere_in_the_ui(tmp_path):
    at = audit_app(tmp_path, client=MismatchClient())
    at.selectbox(key="sample_choice").select("Fake Citation Demo").run()
    click(at, "Audit Brief")
    blob = markdown_blob(at) + " ".join(w.value for w in at.warning) + " ".join(i.value for i in at.info)
    for label in ("Verified Good Law", "Misquoted Judgment", "Fabricated Precedent"):
        assert label in blob
    for banned in ("advocate review", "Needs advocate", "manual review", "Manual Review", "Overruled",
                   "Unindexed", "Ratio Misalignment"):
        assert banned not in blob


def test_api_outage_shows_retry_warning_not_a_review_card_and_retry_resolves(tmp_path):
    outage = {"on": True}

    def flaky_search(q):
        if "Maneka" in q and outage["on"]:
            raise SearchUnavailable("RatelimitException")
        return search(q)

    at = audit_app(tmp_path, search_fn=flaky_search)
    at.text_area(key="brief").set_value(
        "Personal liberty includes travel. Maneka Gandhi v. Union of India, (1978) 1 SCC 248.").run()
    click(at, "Audit Brief")
    assert not at.exception
    assert any("API connection interrupted; click to retry" in w.value for w in at.warning)
    assert "Maneka Gandhi v. Union of India" in " ".join(w.value for w in at.warning)  # named as unchecked
    assert at.session_state["audit"]["verified"] == [] and at.session_state["audit"]["unresolved"] == ["c1"]
    outage["on"] = False
    click(at, "Retry 1 unchecked citation(s)")
    assert not at.exception
    assert at.session_state["audit"]["unresolved"] == []
    assert at.session_state["audit"]["verified"][0]["status"] == "VERIFIED_GOOD_LAW"
    assert not any("API connection interrupted" in w.value for w in at.warning)
    assert "Verified Good Law" in markdown_blob(at)


def test_extraction_outage_shows_retry_audit_button(tmp_path):
    class Down(Client):
        fail = True

        def generate_content(self, **kw):
            if Down.fail:
                raise TimeoutError("deadline")
            return super().generate_content(**kw)

    at = audit_app(tmp_path, client=Down())
    at.text_area(key="brief").set_value("Nothing with a citation here.").run()
    click(at, "Audit Brief")
    assert any("API connection interrupted; click to retry" in w.value for w in at.warning)
    Down.fail = False
    click(at, "Retry audit")
    assert not at.exception and not any("API connection interrupted" in w.value for w in at.warning)
    assert "No citations were detected" in markdown_blob(at)


# ---------- Admin Lab (hidden behind ?dev=...) ----------

def test_admin_lab_benchmark_disabled_without_key(tmp_path):
    at = lab_app(tmp_path, client=None)
    assert next(b for b in at.button if b.label == "Run Benchmark Suite").disabled


def test_admin_lab_benchmark_runs_history_filters_and_category_table(tmp_path):
    at = lab_app(tmp_path)
    at.number_input[0].set_value(3).run()
    click(at, "Run Benchmark Suite")
    assert not at.exception
    bench = at.session_state["bench"]
    assert bench["report"]["total_samples"] == 3
    assert len(db.list_eval_reports(tmp_path / "app.db")) == 1
    blob = markdown_blob(at)
    assert "Critical false-negative rate" in blob and "Misquoted Judgment F1" in blob
    assert "Ratio misalignment" not in blob and "Accuracy by category" in blob
    assert any(s.label == "Select a saved run" for s in at.selectbox)
    exp = next(m for m in at.multiselect if m.label == "Expected verdict")
    pred = next(m for m in at.multiselect if m.label == "Predicted verdict")
    assert not any("OVERRULED" in o or "UNINDEXED" in o for o in list(exp.options) + list(pred.options))


def test_admin_lab_cost_and_architecture_sections_render(tmp_path):
    at = lab_app(tmp_path, section="Cost & Token Economics")
    assert "Estimated monthly saving" in markdown_blob(at)
    at.radio(key="lab_section").set_value("System Architecture").run()
    assert "Latency SLA targets" in markdown_blob(at)
    assert any(s.label == "Inspect a stage" for s in at.selectbox)
    assert "hitl" not in markdown_blob(at).lower()


# ---------- verdict card unit tests ----------

def test_each_verdict_card_has_its_plain_english_explanation_before_the_claim():
    for status in STATUS_META:
        f = sort_findings([cit(1)], [res(1, status, url="https://indiankanoon.org/doc/1/",
                                         text="Judgment text.", holding="What the judgment holds.")])[0]
        out = card_html(f, locked=False, open_=True)
        why = STATUS_META[status]["explain"]
        claim_marker = "Claimed in Brief" if status == "MISQUOTED_JUDGMENT" else "Claimed proposition"
        assert why in out and out.index(why) < out.index(claim_marker)
        assert "Source text from IndianKanoon" in out and "Judgment text." in out
        assert f"cs-verdict-{STATUS_META[status]['cls']}" in out
        locked = card_html(f, locked=True, open_=False)
        assert why not in locked and STATUS_META[status]["label"] in locked
    assert STATUS_META["MISQUOTED_JUDGMENT"]["explain"] == (
        "The judgment exists on IndianKanoon, but does not support the claim made in the brief.")


def test_misquoted_card_is_a_side_by_side_comparison_with_canonical_link():
    f = sort_findings([cit(1, hold="Police may refuse an FIR.")], [res(
        1, "MISQUOTED_JUDGMENT", url="https://indiankanoon.org/doc/10239019/", holding="An FIR is mandatory.")])[0]
    out = card_html(f, locked=False, open_=True)
    assert 'class="cs-compare"' in out
    assert out.index("Claimed in Brief") < out.index("Police may refuse an FIR.") < out.index(
        "Substantive Holding") < out.index("An FIR is mandatory.")
    assert 'href="https://indiankanoon.org/doc/10239019/"' in out
    # falls back to the evidence quote, then to an honest "does not address" line
    q = sort_findings([cit(1)], [res(1, "MISQUOTED_JUDGMENT", quote="Verbatim quote")])[0]
    assert "Verbatim quote" in card_html(q, locked=False, open_=True)
    n = sort_findings([cit(1)], [res(1, "MISQUOTED_JUDGMENT")])[0]
    assert "does not address this point" in card_html(n, locked=False, open_=True)


def test_verdict_palette_matches_the_gazette_spec():
    from src.style import TOKENS
    assert (TOKENS["verified_bar"], TOKENS["verified_bg"]) == ("#1E5E3A", "#EEF7F1")
    assert (TOKENS["misquoted_bar"], TOKENS["misquoted_bg"]) == ("#A25700", "#FEF7E8")
    assert (TOKENS["fabricated_bar"], TOKENS["fabricated_bg"]) == ("#8B1E1E", "#FDF1F1")
    assert STATUS_META["VERIFIED_GOOD_LAW"]["bg"] == "#EEF7F1"
    assert STATUS_META["MISQUOTED_JUDGMENT"]["border"] == "#A25700"
    assert STATUS_META["FABRICATED_PRECEDENT"]["fg"] == TOKENS["fabricated_fg"]


def test_source_text_is_escaped_and_truncated():
    big = "<script>x</script>" + "a" * 5000
    f = sort_findings([cit(1)], [res(1, "MISQUOTED_JUDGMENT", text=big)])[0]
    out = card_html(f, locked=False, open_=True)
    assert "<script>" not in out and "&lt;script&gt;" in out and "(truncated)" in out
    assert len(out) < 4500


def test_legend_and_counters_show_all_three_verdicts_including_zeros():
    legend = legend_html()
    for meta in STATUS_META.values():
        assert meta["label"] in legend and meta["meaning"] in legend
    counts = counts_html([res(1, "FABRICATED_PRECEDENT"), res(2, "FABRICATED_PRECEDENT")])
    assert counts.count("&times;") == 3 and "&times;2" in counts and counts.count("&times;0") == 2
