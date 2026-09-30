import json

from streamlit.testing.v1 import AppTest

from src import ui_kit


def test_fallback_is_used_when_disabled(monkeypatch):
    monkeypatch.setenv("CITESAFE_NO_SHADCN", "1")
    assert ui_kit.shadcn_enabled() is False
    monkeypatch.delenv("CITESAFE_NO_SHADCN")
    assert ui_kit.shadcn_enabled() is (ui_kit._ui is not None)


def test_fallback_widgets_render_text_and_return_values(tmp_path):
    script = tmp_path / "s.py"
    script.write_text(
        "import streamlit as st\nfrom src import ui_kit\n"
        "ui_kit.status_pill('Gemini connected', on=True)\n"
        "ui_kit.metric_card('69-88%', 'x', 'desc <b>', key='m')\n"
        "ui_kit.alert('Heads up', 'detail')\n"
        "clicked = ui_kit.button('Go', key='go')\n"
        "sec = ui_kit.tabs(['One', 'Two'], key='t')\n"
        "st.write('sec=' + sec + ' clicked=' + str(clicked))\n")
    at = AppTest.from_file(str(script), default_timeout=20).run()
    assert not at.exception
    blob = "\n".join(m.value for m in at.markdown)
    assert "Gemini connected" in blob and "cs-on" in blob
    assert "69-88%" in blob and "desc &lt;b&gt;" in blob  # escaped
    assert any("Heads up" in w.value and "detail" in w.value for w in at.warning)
    assert "sec=One clicked=False" in blob
    at.button[0].click().run()
    assert "clicked=True" in "\n".join(m.value for m in at.markdown)
    at.radio(key="t").set_value("Two").run()
    assert "sec=Two" in "\n".join(m.value for m in at.markdown)


def test_shadcn_path_renders_without_errors(tmp_path, monkeypatch):
    """With shadcn enabled the components are opaque to AppTest, but the script must run cleanly."""
    monkeypatch.delenv("CITESAFE_NO_SHADCN", raising=False)
    if not ui_kit.shadcn_enabled():
        return  # package not installed: nothing to smoke-test
    script = tmp_path / "s.py"
    script.write_text(
        "from src import ui_kit\n"
        "ui_kit.status_pill('IndianKanoon connected', on=True, key='p')\n"
        "ui_kit.metric_card('17-34%', 'x', 'desc', key='m')\n"
        "ui_kit.alert('Heads up', 'detail')\n"
        "ui_kit.button('Go', key='go')\n"
        "ui_kit.tabs(['One', 'Two'], key='t')\n")
    at = AppTest.from_file(str(script), default_timeout=30).run()
    assert not at.exception
