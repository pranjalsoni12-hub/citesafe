"""CiteSafe - Streamlit router. Run: streamlit run app.py

Public pages: Home, Vet Citations, Pricing, About, Contact.
The private Admin Lab is only registered for sessions opened with ?dev=<admin key>.
"""
import streamlit as st

from src import db
from src.style import inject_theme
from views import common

st.set_page_config(page_title="CiteSafe | Legal Citation Integrity Engine", layout="wide")
inject_theme()
common.unlock_admin_from_url()
db.init_db(common.get_deps().get("db_path"))

pages = {
    "home": st.Page("views/home.py", title="Home", url_path="home", default=True),
    "vet": st.Page("views/vet.py", title="Vet Citations", url_path="vet-citations"),
    "pricing": st.Page("views/pricing.py", title="Pricing", url_path="pricing"),
    "about": st.Page("views/about.py", title="About", url_path="about"),
    "contact": st.Page("views/contact.py", title="Contact", url_path="contact"),
}
if common.is_admin():  # not registered for anyone else: absent from nav, URL 404s
    pages["lab"] = st.Page("views/lab.py", title="Admin Lab", url_path="admin-lab")
common.PAGES.clear()
common.PAGES.update(pages)

nav = st.navigation(list(pages.values()), position="top")
common.brand_header()
nav.run()
