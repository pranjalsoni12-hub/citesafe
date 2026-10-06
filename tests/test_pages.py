import json
from datetime import date
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from src import content
from views import common

APP_PATH = Path(__file__).resolve().parent.parent / "app.py"
ADMIN = "citesafe_admin_2026"
LALITA = {"href": "https://indiankanoon.org/doc/10239019/", "title": "Lalita Kumari vs Govt.Of U.P.& Ors on 12 November, 2013",
          "body": "Registration of FIR is mandatory."}


from tests._fakes import accusing  # noqa: E402


class Client:
    supported = False

    def __init__(self):
        self.models = self

    def generate_content(self, **kw):
        if kw["contents"].startswith("Extract every"):
            return type("R", (), {"text": "[]"})()
        j = {"holding_supported": self.supported, "confidence": 0.9, "notes": "Contradicts the claim.",
             "supporting_quote": "", "actual_holding": "FIR registration is mandatory under Section 154."}
        if not self.supported:
            j = accusing(kw["contents"], j)
        return type("R", (), {"text": json.dumps(j)})()


def search(q):
    return [LALITA] if "Lalita" in q else []


def make(tmp_path, client=True, param=None):
    at = AppTest.from_file(str(APP_PATH), default_timeout=30)
    at.session_state["test_deps"] = {"client": Client() if client else None, "search_fn": search,
                                     "db_path": tmp_path / "p.db", "throttle": 0.0}
    if param is not None:
        at.query_params["dev"] = param
    return at.run()


def blob(at):
    return "\n".join(m.value for m in at.markdown)


# ---------- Home ----------

def test_masthead_headline_and_story(tmp_path):
    at = make(tmp_path)
    assert not at.exception
    b = blob(at)
    assert "SPECIAL BULLETIN // PRECEDENT INTEGRITY DISPATCH" in b
    assert "Vol. I" in b and date.today().strftime("%Y") in b
    assert "The 11:00 PM Draft. The 10:30 AM Horror." in b
    assert "Your junior used ChatGPT. The citation looks immaculate. But does it exist?" in b
    for line in ("11:30 PM", "Your junior hands you a draft. The SCC citation fits your proposition like a glove.",
                 "10:30 AM", "Silence.", "The citation is an outright phantom."):
        assert line in b


def test_research_grid_matches_the_cited_sources(tmp_path):
    b = blob(make(tmp_path))
    assert "69–88%" in b and "17%–34%" in b
    assert "Base Hallucination" in b and "Misgrounding Trap" in b and "Courts Are Responding" in b
    assert "Stanford RegLab" in b and "Large Legal Fictions" in b and "Hallucination-Free?" in b
    assert "Pooja Ramesh Singh" in b and "KMG Wires" in b and "Greenopolis" in b
    assert "contempt" not in b.lower()  # no source supports it


def test_exhibits_show_the_two_failure_modes(tmp_path):
    b = blob(make(tmp_path))
    assert "Dhanraj Bearings Ltd." in b and "Fabricated Precedent" in b
    assert "invented for the demonstration" in b
    assert "Lalita Kumari v. Govt. of U.P." in b and "Misquoted Judgment" in b
    assert "Claimed in Brief" in b and "Substantive Holding" in b and "Section 154 CrPC" in b


def test_live_exhibit_runs_the_real_pipeline(tmp_path):
    at = make(tmp_path)
    next(x for x in at.button if x.label == "Run this check live" and x.key == "live_b").click().run()
    assert not at.exception
    b = blob(at)
    assert "FIR registration is mandatory under Section 154." in b
    at = make(tmp_path)
    next(x for x in at.button if x.key == "live_a").click().run()
    assert at.session_state["exhibit_a"]["verified"][0]["status"] == "FABRICATED_PRECEDENT"


def test_live_buttons_hidden_without_gemini(tmp_path):
    at = make(tmp_path, client=False)
    assert not any(str(x.key).startswith("live_") for x in at.button)


def test_home_has_sub_badge_eyebrow_and_embedded_vetting_widget(tmp_path):
    at = make(tmp_path)
    b = blob(at)
    assert content.SUB_BADGE in b and content.EYEBROW in b
    assert at.text_area(key="brief") is not None and any(t.label == "Audit Brief" for t in at.button)
    assert "Brief input" in b


def test_vet_page_runs_the_same_widget(tmp_path):
    at = make(tmp_path)
    at.switch_page("views/vet.py").run()
    assert not at.exception
    at.text_area(key="brief").set_value("The Supreme Court held that police may refuse to register an FIR in Lalita Kumari v. Govt. of U.P., (2014) 2 SCC 1.").run()
    next(t for t in at.button if t.label == "Audit Brief").click().run()
    assert not at.exception
    assert at.session_state["audit"]["verified"][0]["status"] == "MISQUOTED_JUDGMENT"
    assert "Citation Integrity Score" in blob(at)


# ---------- Pricing / About / Contact ----------

def test_pricing_tiers(tmp_path):
    at = make(tmp_path)
    at.switch_page("views/pricing.py").run()
    b = blob(at)
    assert not at.exception
    for s in ("Single Brief", "₹49", "Instant 1-brief vetting", "Chamber Monthly", "₹599", "Up to 15 briefs",
              "Senior Counsel", "₹999", "Up to 30 briefs", "Priority queue"):
        assert s in b
    assert any("Payments are not enabled" in c.value for c in at.caption)


def test_about_page_and_honest_privacy_copy(tmp_path):
    at = make(tmp_path)
    at.switch_page("views/about.py").run()
    b = blob(at)
    assert not at.exception
    assert "Built by a Litigator, for Litigators" in b and "7+ years of commercial litigation" in b
    assert "Delhi High Court" in b and "Supreme Court of India" in b
    assert "stateless" in b and "does not log or store your drafts" in b and "does not train any model" in b
    assert "training on inputs disabled" in b


def test_contact_shows_unconfigured_placeholders_then_configured_values(tmp_path, monkeypatch):
    at = make(tmp_path)
    at.switch_page("views/contact.py").run()
    assert blob(at).count("not configured yet") == 3
    monkeypatch.setenv("CITESAFE_SUPPORT_EMAIL", "help@example.test")
    at = make(tmp_path)
    at.switch_page("views/contact.py").run()
    assert "help@example.test" in blob(at) and blob(at).count("not configured yet") == 2


def test_contact_form_validates_and_saves_inquiry(tmp_path):
    from src import db
    at = make(tmp_path)
    at.switch_page("views/contact.py").run()
    at.text_input[0].set_value("Asha"); at.text_input[1].set_value("not-an-email")
    at.text_area[0].set_value("Hello"); at.run()
    next(b for b in at.button if b.label == "Send inquiry").click().run()
    assert at.error and db.list_inquiries(tmp_path / "p.db") == []
    at.text_input[1].set_value("asha@example.test"); at.run()
    next(b for b in at.button if b.label == "Send inquiry").click().run()
    rows = db.list_inquiries(tmp_path / "p.db")
    assert len(rows) == 1 and rows[0]["email"] == "asha@example.test" and rows[0]["message"] == "Hello"


# ---------- Admin gate ----------

def nav_keys():
    return set(common.PAGES)


def test_admin_lab_absent_without_or_with_wrong_key(tmp_path):
    for param in (None, "", "wrong-key", ADMIN + "x"):
        at = make(tmp_path, param=param)
        assert nav_keys() == {"home", "vet", "pricing", "about", "contact"}
        assert "Admin Lab" not in blob(at)
        assert not at.session_state["admin"] if "admin" in at.session_state else True


def test_admin_lab_registered_with_key_and_persists_after_navigation(tmp_path):
    at = make(tmp_path, param=ADMIN)
    assert nav_keys() == {"home", "vet", "pricing", "about", "contact", "lab"}
    at.switch_page("views/vet.py").run()  # navigation drops the query param...
    assert "lab" in nav_keys()  # ...but the session stays unlocked
    at.switch_page("views/lab.py").run()
    assert not at.exception and "Admin Lab" in blob(at)


def test_a_fresh_session_without_the_key_never_sees_the_lab(tmp_path):
    make(tmp_path, param=ADMIN)
    assert "lab" in nav_keys()
    make(tmp_path)  # new AppTest = new session
    assert "lab" not in nav_keys()


def test_admin_key_can_be_overridden_by_env(tmp_path, monkeypatch):
    monkeypatch.setenv("CITESAFE_ADMIN_KEY", "my-own-secret")
    make(tmp_path, param=ADMIN)
    assert "lab" not in nav_keys()  # the default key no longer works
    make(tmp_path, param="my-own-secret")
    assert "lab" in nav_keys()


def test_admin_key_comparison_helpers(monkeypatch):
    assert common.admin_key() == ADMIN
    monkeypatch.setenv("CITESAFE_ADMIN_KEY", " spaced ")
    assert common.admin_key() == "spaced"
