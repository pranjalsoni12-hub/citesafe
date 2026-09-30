"""Contact: support details (from config) and an inquiry form saved to SQLite."""
import re

import streamlit as st

from src import content, db
from src.ui_helpers import esc
from views.common import config_value, get_deps

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def render() -> None:
    st.markdown('<h1 class="cs-headline">Contact</h1>', unsafe_allow_html=True)
    left, right = st.columns(2, gap="large")
    with left:
        rows = "".join(
            f'<p><b>{esc(label)}:</b> {esc(config_value(env)) or "<i>not configured yet</i>"}</p>'
            for label, env in content.CONTACT_FIELDS)
        st.markdown(f'<div class="cs-paper"><h3 class="cs-serif">Chamber support</h3>{rows}</div>',
                    unsafe_allow_html=True)
    with right:
        st.warning(content.CONTACT_WARNING)
        with st.form("inquiry_form", clear_on_submit=True):
            name = st.text_input("Name")
            email = st.text_input("Email")
            message = st.text_area("Message", height=140)
            sent = st.form_submit_button("Send inquiry")
        if sent:
            name, email, message = name.strip(), email.strip(), message.strip()
            if not (name and message):
                st.error("Please enter your name and a message.")
            elif not EMAIL_RE.match(email):
                st.error("Please enter a valid email address.")
            else:
                db.insert_inquiry(name, email, message, get_deps().get("db_path"))
                st.success("Thank you. Your inquiry has been received.")


if __name__ == "__main__":
    render()
