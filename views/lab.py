"""Admin Lab: benchmark, cost model and architecture notes. Only reachable with the admin key."""
import pandas as pd
import streamlit as st

from src import db, evals
from src.retriever import ik_status
from src.ui_helpers import (
    DEFAULT_COST, NODE_SPECS, PIPELINE_DOT, SLA_TARGETS, STATUS_META, cost_model, metric_card_html,
)
from src import ui_kit
from views.common import get_deps

def _pct(x: float) -> str:
    return f"{x * 100:.1f}%"


def _metric_grid(rep: dict) -> None:
    fnr = rep["critical_false_negative_rate"]
    cards = [
        ("Retrieval Recall@1", _pct(rep["retrieval_recall_at_1"]), "expected doc = top hit", ""),
        ("Query relaxation rate", _pct(rep["query_relaxation_rate"]), "needed the retry", ""),
        ("Hallucination precision", _pct(rep["hallucination_precision"]), "Fabricated flags that were real", ""),
        ("Hallucination recall", _pct(rep["hallucination_recall"]), "fakes caught", ""),
        ("Critical false-negative rate", _pct(fnr), "target 0.0% - fake marked good law",
         "good" if fnr == 0 else "bad"),
        ("Faithfulness", _pct(rep["faithfulness_score"]), "LLM quote found in source", ""),
        ("Misquoted Judgment F1", f"{rep['ratio_misalignment_f1']:.2f}", "proposition mismatch", ""),
        ("Cache hit ratio", _pct(rep["cache_hit_ratio"]), "served from SQLite", ""),
        ("Avg latency", f"{rep['avg_latency_ms']:,.0f} ms", "per citation, end to end", ""),
    ]
    for start in range(0, len(cards), 3):
        cols = st.columns(3)
        for col, (l, v, s, t) in zip(cols, cards[start:start + 3]):
            col.markdown(metric_card_html(l, v, s, t), unsafe_allow_html=True)


def _rows_frame(rows: list) -> pd.DataFrame:
    def url_match(r):
        if not r["expected_url"]:
            return None
        accepted = {evals._doc_id(r["expected_url"])} | {evals._doc_id(u) for u in r["alt_urls"]}
        return evals._doc_id(r["canonical_url"]) in accepted
    return pd.DataFrame([{
        "id": r["id"], "case": r["case_name"], "category": r["category"],
        "expected": r["expected_status"], "predicted": r["predicted_status"],
        "correct": r["expected_status"] == r["predicted_status"], "url_match": url_match(r),
        "confidence": r["confidence"], "source": r["source"], "relaxed": r["relaxed"],
        "latency_ms": round(r["latency_ms"]), "notes": r["notes"],
    } for r in rows])



def _benchmark(deps: dict, has_key: bool) -> None:
    st.markdown("#### Evaluation benchmark suite")
    st.caption("50 gold-standard citations (20 authentic, 10 fabricated, 10 overruled, 10 proposition "
               "mismatches) run through the full pipeline. Live runs use DuckDuckGo and Gemini and "
               "add to the local precedent cache.")
    gold = evals.load_gold()
    c1, c2 = st.columns([1, 2])
    n_run = c1.number_input("Records to run", min_value=1, max_value=len(gold), value=len(gold), step=1)
    if ik_status() != "missing":
        c2.info("IndianKanoon API is connected: a full run makes up to ~3 API calls per record (2 searches + 1 document fetch) and "
                "uses your API quota.")
    if not has_key:
        c2.warning("Add a Gemini key in the sidebar to run the benchmark. Previous runs remain viewable below.")
    if st.button("Run Benchmark Suite", disabled=not has_key):
        bar = st.progress(0.0, text="Starting…")

        def _progress(i, n, row):
            bar.progress(i / n, text=f"{i}/{n} · {row['id']} · expected {row['expected_status']} → "
                                     f"got {row['predicted_status']}")
        st.session_state["bench"] = evals.run_benchmark(
            gold[: int(n_run)], search_fn=deps.get("search_fn"), client=deps["client"],
            db_path=deps.get("db_path"), progress=_progress, throttle_s=deps.get("throttle", 1.0))
        bar.empty()
        st.success(f"Run {st.session_state['bench']['report']['run_id']} complete and saved.")

    bench = st.session_state.get("bench")
    if bench:
        st.markdown(f"##### Latest run · `{bench['report']['run_id']}` · accuracy "
                    f"{_pct(bench['metrics']['accuracy'])}")
        _metric_grid(bench["report"])
        frame = _rows_frame(bench["rows"])
        st.markdown("##### Confusion matrix (rows = expected, columns = predicted)")
        st.dataframe(pd.DataFrame(bench["metrics"]["confusion"]).T, width="stretch")
        st.markdown("##### Accuracy by category")
        st.dataframe(pd.DataFrame(bench["metrics"]["category_accuracy"]).T[["n", "correct", "accuracy"]],
                     width="stretch")
        st.caption("'overruled' records are real judgments that were later overruled; the 3-verdict "
                   "engine ignores later history, so Verified is their expected verdict by design.")
        st.markdown("##### Per-record results")
        f1, f2, f3 = st.columns(3)
        pretty = lambda k: STATUS_META[k]["label"] if k in STATUS_META else k.replace("_", " ").title()
        exp_sel = f1.multiselect("Expected verdict", list(STATUS_META), format_func=pretty)
        pred_sel = f2.multiselect("Predicted verdict", list(STATUS_META) + evals.NO_RESULT, format_func=pretty)
        only_wrong = f3.checkbox("Only incorrect")
        view = frame
        if exp_sel:
            view = view[view["expected"].isin(exp_sel)]
        if pred_sel:
            view = view[view["predicted"].isin(pred_sel)]
        if only_wrong:
            view = view[~view["correct"]]
        st.dataframe(view, width="stretch", hide_index=True)

    st.markdown("##### Run history")
    history = db.list_eval_reports(deps.get("db_path"))
    if not history:
        st.info("No saved runs yet.")
    else:
        labels = {h["run_id"]: f"{h['executed_at']} · {h['run_id']} · n={h['total_samples']}"
                  for h in history}
        pick = st.selectbox("Select a saved run", list(labels), format_func=labels.get)
        _metric_grid(next(h for h in history if h["run_id"] == pick))
        hist_df = pd.DataFrame(history)
        st.dataframe(hist_df, width="stretch", hide_index=True)
        if len(hist_df) > 1:
            st.line_chart(hist_df.set_index("executed_at")[
                ["hallucination_recall", "retrieval_recall_at_1", "critical_false_negative_rate"]])




def _cost() -> None:
    st.markdown("#### Cost & token economics")
    st.caption("An illustrative model driven by the assumptions below - **not measured spend**. "
               "Replace the prices with your provider's current rates.")
    p = dict(DEFAULT_COST)
    a1, a2, a3 = st.columns(3)
    p["briefs_per_month"] = a1.number_input("Briefs / month", 1, 100000, DEFAULT_COST["briefs_per_month"])
    p["citations_per_brief"] = a1.number_input("Citations / brief", 1, 200, DEFAULT_COST["citations_per_brief"])
    p["cache_hit_rate"] = a1.slider("Cache hit rate", 0.0, 0.95, DEFAULT_COST["cache_hit_rate"], 0.05)
    p["naive_in_tokens"] = a2.number_input("Naive RAG input tokens / citation", 100, 50000, DEFAULT_COST["naive_in_tokens"])
    p["naive_out_tokens"] = a2.number_input("Naive RAG output tokens / citation", 10, 5000, DEFAULT_COST["naive_out_tokens"])
    p["search_per_1k"] = a2.number_input("Paid search API $ / 1,000 queries", 0.0, 100.0, DEFAULT_COST["search_per_1k"])
    p["cs_in_tokens"] = a3.number_input("CiteSafe input tokens / citation", 50, 20000, DEFAULT_COST["cs_in_tokens"])
    p["cs_out_tokens"] = a3.number_input("CiteSafe output tokens / citation", 10, 5000, DEFAULT_COST["cs_out_tokens"])
    p["price_in_per_m"] = a3.number_input("LLM $ / 1M input tokens", 0.0, 100.0, DEFAULT_COST["price_in_per_m"])
    p["price_out_per_m"] = a3.number_input("LLM $ / 1M output tokens", 0.0, 100.0, DEFAULT_COST["price_out_per_m"])
    b1, b2, b3 = st.columns(3)
    p["zero_hit_share"] = b1.slider("Share of citations with zero hits (skip LLM)", 0.0, 0.9, DEFAULT_COST["zero_hit_share"], 0.05)
    p["relax_rate"] = b2.slider("Query relaxation rate", 0.0, 1.0, DEFAULT_COST["relax_rate"], 0.05)
    p["ik_api_per_1k"] = b1.number_input("IndianKanoon API $ / 1,000 queries (0 = DuckDuckGo only)", 0.0, 1000.0, DEFAULT_COST["ik_api_per_1k"])
    p["free_tier_rpd"] = b3.number_input("Gemini free-tier requests / day (check current limits)", 1, 100000, DEFAULT_COST["free_tier_rpd"])
    m = cost_model(p)

    table = pd.DataFrame([
        {"": "Search queries / month", "Naive RAG": f"{m['naive_search_calls']:,.0f}",
         "CiteSafe": f"{m['cs_search_calls']:,.0f}"},
        {"": "LLM calls / month", "Naive RAG": f"{m['citations']:,.0f}", "CiteSafe": f"{m['cs_llm_calls']:,.0f}"},
        {"": "Search cost", "Naive RAG": f"${m['naive_search_calls'] / 1000 * p['search_per_1k']:,.2f}", "CiteSafe": f"${m['cs_search_cost']:,.2f}" + (" (IndianKanoon API)" if p["ik_api_per_1k"] else " (DuckDuckGo)")},
        {"": "Monthly cost", "Naive RAG": f"${m['naive']:,.2f}", "CiteSafe": f"${m['citesafe_free_tier']:,.2f} (free tier)"},
        {"": "CiteSafe if LLM were fully paid", "Naive RAG": "-", "CiteSafe": f"${m['citesafe_paid_equivalent']:,.2f}"},
    ]).set_index("")
    st.dataframe(table, width="stretch")
    k1, k2, k3 = st.columns(3)
    k1.markdown(metric_card_html("Estimated monthly saving", f"${m['savings']:,.2f}",
                                 f"{m['savings_pct']:.0f}% vs naive RAG", "good"), unsafe_allow_html=True)
    k2.markdown(metric_card_html("LLM calls / day", f"{m['cs_calls_per_day']:,.0f}",
                                 f"free-tier limit {p['free_tier_rpd']:,}",
                                 "good" if m["fits_free_tier"] else "bad"), unsafe_allow_html=True)
    k3.markdown(metric_card_html("Fits free tier?", "Yes" if m["fits_free_tier"] else "No",
                                 "overflow priced at paid rates" if not m["fits_free_tier"] else "$0 infrastructure"),
                unsafe_allow_html=True)
    st.markdown("##### Monthly cost comparison")
    st.bar_chart(pd.DataFrame({"USD / month": {"Naive RAG": m["naive"],
                                               "CiteSafe (free tier)": m["citesafe_free_tier"],
                                               "CiteSafe (LLM fully paid)": m["citesafe_paid_equivalent"]}}))
    st.markdown("##### Cost as volume grows")
    volumes = [100, 250, 500, 1000, 2500, 5000]
    curve = pd.DataFrame({
        "Naive RAG": [cost_model({**p, "briefs_per_month": v})["naive"] for v in volumes],
        "CiteSafe": [cost_model({**p, "briefs_per_month": v})["citesafe_free_tier"] for v in volumes],
    }, index=pd.Index(volumes, name="briefs / month"))
    st.line_chart(curve)
    st.caption("Where the savings come from: (1) the SQLite cache removes repeat searches, (2) "
               "DuckDuckGo (or your IndianKanoon API rate, if entered above) replaces a paid search API, (3) Gemini sees a ~3,500-token claim-relevant excerpt instead "
               "of the full judgment, and (4) zero-hit citations never reach the LLM. Cached citations "
               "are still checked against the claimed proposition, so the cache saves search calls, "
               "not LLM calls.")




def _architecture(deps: dict) -> None:
    st.markdown("#### System architecture")
    st.graphviz_chart(PIPELINE_DOT, width="stretch")
    node = st.selectbox("Inspect a stage", list(NODE_SPECS))
    spec = NODE_SPECS[node]
    st.markdown(f'<div class="cs-panel"><b>What it does.</b> {spec["does"]}<br><br>'
                f'<b>Fallback behaviour.</b> {spec["fallback"]}</div>', unsafe_allow_html=True)
    st.markdown("##### Latency SLA targets (design targets, not measurements)")
    sla = pd.DataFrame(SLA_TARGETS, columns=["Stage", "Target (ms)"])
    st.dataframe(sla, width="stretch", hide_index=True)
    cold = sum(ms for s, ms in SLA_TARGETS if s != "Search: relaxed retry (when needed)")
    st.markdown(f"Per-citation budget: **~{cold / 1000:.1f} s** on a cache miss without relaxation, "
                f"**~{(cold + 2500) / 1000:.1f} s** with the relaxed retry.")
    st.bar_chart(sla.set_index("Stage"))
    latest = db.list_eval_reports(deps.get("db_path"))
    if latest:
        st.info(f"Last measured average latency: **{latest[0]['avg_latency_ms']:,.0f} ms** per citation "
                f"(run `{latest[0]['run_id']}`).")
    st.markdown("##### Failure handling")
    st.markdown(
        "- **Rate limit (429), timeout or outage** &rarr; retried automatically in the background (3 attempts, 2 s then 4 s backoff).\n"
        "- **Still failing after retries** &rarr; no verdict is guessed: an *API connection interrupted* warning appears with a Retry button that re-checks only those citations.\n"
        "- **Unrelated page returned** &rarr; the title gate rejects it, as if nothing was found.\n"
        "- **Zero matches after the relaxed retry** &rarr; *Fabricated Precedent*.",
        unsafe_allow_html=True)


def render() -> None:
    deps = get_deps()
    has_key = deps["client"] is not None
    st.markdown('<p class="cs-nav-title">Admin Lab</p>'
                '<p class="cs-caption">Private tools: not visible to advocates.</p>', unsafe_allow_html=True)
    section = ui_kit.tabs(["Evaluation Benchmark", "Cost & Token Economics", "System Architecture", "Inquiries"],
                          key="lab_section")
    if section == "Evaluation Benchmark":
        _benchmark(deps, has_key)
    elif section == "Cost & Token Economics":
        _cost()
    elif section == "Inquiries":
        rows = db.list_inquiries(deps.get("db_path"))
        st.dataframe(pd.DataFrame(rows), use_container_width=True) if rows else st.caption("No inquiries yet.")
    else:
        _architecture(deps)


if __name__ == "__main__":
    render()
