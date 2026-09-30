"""Home: the problem, the evidence, two failure modes, and the embedded Vet Citations widget."""
import html

import streamlit as st

from src import content, ui_kit
from src.graph import audit_brief
from src.resilience import APIUnavailable
from src.ui_helpers import STATUS_META, badge_html, card_html, esc, sort_findings
from views.common import get_deps
from views.vetting import render_vetting_widget


def _run_live(exhibit_key: str, brief: str) -> None:
    deps = get_deps()
    with st.spinner("Checking against IndianKanoon…"):
        try:
            st.session_state[f"exhibit_{exhibit_key}"] = audit_brief(
                brief, search_fn=deps.get("search_fn"), client=deps["client"], db_path=deps.get("db_path"))
        except APIUnavailable:
            st.session_state[f"exhibit_{exhibit_key}"] = "interrupted"


def _exhibit(col, key: str, ex: dict) -> None:
    meta = STATUS_META[ex["status"]]
    with col:
        body = [f'<div class="cs-exhibit-tag">{esc(ex["tag"])}</div>',
                f'<p class="cs-case" style="margin:.3rem 0">{esc(ex["citation"])}</p>',
                badge_html(ex["status"])]
        if ex["status"] == "MISQUOTED_JUDGMENT":
            body.append('<div class="cs-compare"><div class="cs-compare-col cs-claim">'
                        f'<div class="cs-compare-h">Claimed in Brief</div><div>{esc(ex["claim"])}</div></div>'
                        '<div class="cs-compare-col cs-holding"><div class="cs-compare-h">Substantive Holding</div>'
                        f'<div>{esc(ex["holding"])}</div></div></div>')
        else:
            body.append(f'<p style="margin:.5rem 0"><b>Claimed:</b> {esc(ex["claim"])}</p>')
        body.append(f'<p class="cs-explain">{esc(ex["outcome"])}</p>')
        if ex.get("note"):
            body.append(f'<p class="cs-sources">{esc(ex["note"])}</p>')
        st.markdown(f'<div class="cs-exhibit cs-verdict-{meta["cls"]}">{"".join(body)}</div>',
                    unsafe_allow_html=True)
        deps = get_deps()
        if deps["client"] is not None and ui_kit.button(
                "Run this check live", key=f"live_{key}", primary=False,
                help="Sends this exhibit through the real verification pipeline"):
            _run_live(key, ex["brief"])
        result = st.session_state.get(f"exhibit_{key}")
        if result == "interrupted":
            ui_kit.alert("API connection interrupted; click to retry")
        elif result and result["verified"]:
            f = sort_findings(result["extracted"], result["verified"])[0]
            st.markdown(card_html(f, locked=False, open_=True), unsafe_allow_html=True)
        elif result and result["unresolved"]:
            ui_kit.alert("API connection interrupted; click to retry")


def render() -> None:
    st.markdown(f'<div class="cs-masthead"><b>{esc(content.MASTHEAD_TITLE)}</b>'
                f'<span>{esc(content.masthead_meta())}</span></div>', unsafe_allow_html=True)
    st.markdown(f'<span class="cs-badge">{esc(content.SUB_BADGE)}</span>', unsafe_allow_html=True)
    st.markdown(f'<p class="cs-exhibit-tag">{esc(content.EYEBROW)}</p>'
                f'<h1 class="cs-headline">{esc(content.HEADLINE)}</h1>'
                f'<p class="cs-subhead">{esc(content.SUBHEAD)}</p>', unsafe_allow_html=True)
    story = "".join(
        f'<p>{f"<span class=cs-time>{esc(t)}</span> " if t else ""}{esc(txt)}</p>' for t, txt in content.STORY)
    st.markdown(f'<div class="cs-paper cs-story">{story}</div>', unsafe_allow_html=True)

    st.markdown("### What the research says")
    cols = st.columns(3, gap="medium")
    for col, card in zip(cols, content.RESEARCH_CARDS):
        with col:
            ui_kit.metric_card(card["label"], card["value"], card["text"], key=f"research_{card['key']}")
            st.markdown(f'<div class="cs-sources">{esc(card["source"])}</div>', unsafe_allow_html=True)

    st.markdown("### Two ways a citation fails")
    a, b = st.columns(2, gap="medium")
    _exhibit(a, "a", content.EXHIBIT_A)
    _exhibit(b, "b", content.EXHIBIT_B)

    st.markdown("### Vet Citations")
    render_vetting_widget()


if __name__ == "__main__":
    render()
