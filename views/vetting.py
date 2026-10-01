"""The Vet Citations widget: shared by the Home page and the Vet Citations page."""
import streamlit as st

from src.documents import DocumentError, extract_text
from src.graph import audit_brief, retry_unresolved
from src.llm import provider_name
from src.resilience import APIUnavailable
from src.retriever import ik_status
from src import ui_kit
from src.ui_helpers import (
    FREE_UNLOCKED_CARDS, SAMPLES, card_html, counts_html, gauge_svg, legend_html, sort_findings,
)
from views.common import get_deps


def _load_sample() -> None:
    choice = st.session_state.get("sample_choice")
    if choice in SAMPLES:
        st.session_state["brief"] = SAMPLES[choice]


def _on_upload() -> None:
    """Runs only when the uploaded file changes, so later edits to the text area are never overwritten."""
    st.session_state["upload_error"] = st.session_state["upload_note"] = None
    f = st.session_state.get("brief_file")
    if f is None:
        return
    try:
        text = extract_text(f.name, f.getvalue())
    except DocumentError as e:
        st.session_state["upload_error"] = str(e)
        return
    st.session_state["brief"] = text
    st.session_state["upload_note"] = f"Loaded {f.name}: {len(text.split()):,} words. You can edit the text below."


def _connection_header(deps: dict) -> None:
    ik = ik_status()
    c1, c2, c3 = st.columns([1.2, 1.2, 3], vertical_alignment="center")
    with c1:
        ui_kit.status_pill({"connected": "IndianKanoon connected", "error": "IndianKanoon: fallback mode",
                            "missing": "IndianKanoon: DuckDuckGo mode"}[ik], on=(ik == "connected"),
                           key="pill_ik")
    with c2:
        ok = deps["client"] is not None
        ui_kit.status_pill(f"{provider_name(deps['client'])} connected" if ok else "AI model: no key", on=ok, key="pill_llm")
    with c3:
        with st.expander("Connection settings"):
            st.text_input("Gemini API key (this session only; used when no Groq key is configured)", type="password", key="gemini_key",
                          help="Never written to disk. Leave blank to use the GEMINI_API_KEY environment "
                               "variable.")
            if deps["client"] is None:
                st.caption("Without an AI model key (Groq or Gemini), citations that exist on IndianKanoon can't be assessed; "
                           "only Fabricated Precedent verdicts (no match found) are possible.")
            if ik == "missing":
                st.caption("IndianKanoon API not configured - using DuckDuckGo. Set INDIANKANOON_API_TOKEN "
                           "in .streamlit/secrets.toml.")


def render_vetting_widget() -> None:
    deps = get_deps()
    _connection_header(deps)

    left, right = st.columns(2, gap="large")

    with left:
        st.markdown("#### Brief input")
        st.selectbox("Quick-load sample", ["—"] + list(SAMPLES), key="sample_choice", on_change=_load_sample)
        st.file_uploader("Upload a brief (PDF, DOCX or TXT)", type=["pdf", "docx", "txt"],
                         key="brief_file", on_change=_on_upload,
                         help="Read in memory to fill the text area below; the file is not saved.")
        if st.session_state.get("upload_error"):
            st.error(st.session_state["upload_error"])
        elif st.session_state.get("upload_note"):
            st.caption(st.session_state["upload_note"])
        text = st.text_area("Paste a brief or petition", key="brief", height=380,
                            placeholder="Paste the text of your brief, petition or written submissions…",
                            label_visibility="collapsed")
        st.caption(f"{len(text.split()):,} words")
        run = ui_kit.button("Audit Brief", key="audit_run", disabled=not text.strip())

    def _run_audit() -> None:
        with st.spinner("Extracting citations and checking them against IndianKanoon…"):
            try:
                st.session_state["audit"] = audit_brief(
                    text, search_fn=deps.get("search_fn"), client=deps["client"], db_path=deps.get("db_path"))
                st.session_state["audit_error"] = None
                st.session_state["interrupted"] = False
            except APIUnavailable:  # e.g. Gemini extraction fallback stayed down after retries
                st.session_state["audit"] = None
                st.session_state["interrupted"] = True
                st.toast("API connection interrupted; click to retry", icon="⚠️")
            except Exception as e:  # surface, don't crash the app
                st.session_state["audit"] = None
                st.session_state["audit_error"] = f"{type(e).__name__}: {e}"

    def _retry_unchecked() -> None:
        with st.spinner("Retrying the unchecked citations…"):
            st.session_state["audit"] = retry_unresolved(
                st.session_state["audit"], search_fn=deps.get("search_fn"), client=deps["client"],
                db_path=deps.get("db_path"))
        if st.session_state["audit"]["unresolved"]:
            st.toast("API connection interrupted; click to retry", icon="⚠️")

    if run:
        _run_audit()
        if (st.session_state.get("audit") or {}).get("unresolved"):
            st.toast("API connection interrupted; click to retry", icon="⚠️")

    with right:
        st.markdown("#### Audit results")
        st.markdown(legend_html(), unsafe_allow_html=True)
        if st.session_state.get("audit_error"):
            st.error(f"The audit could not complete: {st.session_state['audit_error']}")
        state = st.session_state.get("audit")
        if not state and st.session_state.get("interrupted"):
            ui_kit.alert("API connection interrupted; click to retry")
            if ui_kit.button("Retry audit", key="retry_audit"):
                _run_audit()
                st.rerun()
        elif not state:
            st.info("Load a sample or paste a brief, then press **Audit Brief**.")
        elif not state["extracted"]:
            st.markdown('<div class="cs-panel cs-gauge">' + gauge_svg(state["audit_score"]) +
                        '<p>No citations were detected in this text.</p></div>', unsafe_allow_html=True)
        else:
            findings = sort_findings(state["extracted"], state["verified"])
            unresolved = state["unresolved"]
            st.markdown('<div class="cs-panel cs-gauge"><b class="cs-serif">Citation Integrity Score</b>' +
                        gauge_svg(state["audit_score"]) +
                        f'<p class="cs-muted">Based on {len(findings)} of {len(state["extracted"])} '
                        'citations</p></div>', unsafe_allow_html=True)
            st.markdown(counts_html(state["verified"]), unsafe_allow_html=True)
            if unresolved:
                names = {c["id"]: (c["case_name"] or c["raw_text"]) for c in state["extracted"]}
                ui_kit.alert("API connection interrupted; click to retry",
                             "Not yet checked: " + "; ".join(names[i] for i in unresolved))
                if ui_kit.button(f"Retry {len(unresolved)} unchecked citation(s)", key="retry_unchecked"):
                    _retry_unchecked()
                    st.rerun()
            st.caption("Most serious findings are listed first.")
            for i, f in enumerate(findings):
                locked = i >= FREE_UNLOCKED_CARDS
                st.markdown(card_html(f, locked=locked, open_=(i < FREE_UNLOCKED_CARDS)),
                            unsafe_allow_html=True)
            if len(findings) > FREE_UNLOCKED_CARDS:
                if ui_kit.button("Unlock full report", key="unlock"):
                    st.info("Full diagnostics are part of CiteSafe Pro, which is not enabled in this "
                            "MVP. No payment is collected here.")
