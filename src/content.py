"""Editorial copy for the public pages (kept out of the view code so tests can assert on it)."""
from datetime import date
from typing import List, Optional

MASTHEAD_TITLE = "SPECIAL BULLETIN // PRECEDENT INTEGRITY DISPATCH"
SUB_BADGE = "Built by a Litigator for Courtroom Practice"
EYEBROW = "CONCEIVED IN CHAMBERS · BUILT BY A LITIGATOR"
HEADLINE = "The 11:00 PM Draft. The 10:30 AM Horror."
SUBHEAD = "Your junior used ChatGPT. The citation looks immaculate. But does it exist?"
STORY = [
    ("11:30 PM", "Your junior hands you a draft. The SCC citation fits your proposition like a glove."),
    ("10:30 AM", "Court Room 3. The judge leans forward: ‘Counsel, quote the paragraph.’"),
    (None, "Silence."),
    (None, "The citation is an outright phantom. Or worse: the judge read it, and the court ruled the exact opposite."),
]


def masthead_meta(today: Optional[date] = None) -> str:
    d = today or date.today()
    return f"Vol. I · No. 1 · {d.strftime('%A, %d %B %Y')}"


RESEARCH_CARDS = [
    {"key": "base", "value": "69–88%", "label": "Base Hallucination",
     "text": ("General-purpose LLMs hallucinated 69% (ChatGPT 3.5) to 88% (Llama 2) of the time on "
              "verifiable questions about US federal court cases."),
     "source": "Stanford RegLab & HAI, “Large Legal Fictions” (Dahl et al., 2024)"},
    {"key": "misgrounding", "value": "17%–34%", "label": "The Misgrounding Trap",
     "text": ("Even commercial legal-research AI gave incorrect or misgrounded answers — including real "
              "sources that do not support the claim — in 17%+ (Lexis+ AI, Ask Practical Law AI) to 34%+ "
              "(Westlaw AI-Assisted Research) of benchmark queries."),
     "source": "Stanford & Yale, “Hallucination-Free?” (Magesh et al., J. Empirical Legal Studies, 2025)"},
    {"key": "courts", "value": "Sanctions", "label": "Courts Are Responding",
     "text": ("Supreme Court (2026, Pooja Ramesh Singh v. J&K Bank): set aside NCLT/NCLAT orders built on "
              "fabricated AI judgments; citing unverified AI judgments is professional misconduct. "
              "Bombay HC (Oct 2025, KMG Wires v. National Faceless Assessment Centre): quashed a ₹27.91 "
              "crore assessment resting on non-existent case laws. Delhi HC (Sept 2025, Greenopolis Welfare "
              "Association): petition withdrawn after opposing counsel showed cited precedents did not exist "
              "or were misquoted."),
     "source": "Bar & Bench; LiveLaw; Verdictum reports of the orders"},
]

EXHIBIT_A = {
    "tag": "Exhibit A · Fabricated Precedent",
    "status": "FABRICATED_PRECEDENT",
    "citation": "Dhanraj Bearings Ltd. v. Mohan Lal Kapoor, 2022:DHC:91234",
    "claim": "Delay in filing a written statement in a commercial suit is condonable up to one hundred and "
             "eighty days.",
    "outcome": "No matching judgment exists on IndianKanoon. The reporter number is impossible for the "
               "Delhi High Court.",
    "note": "Illustrative exhibit: this citation was invented for the demonstration.",
    "brief": ("Delay in filing a written statement in a commercial suit is condonable up to one hundred and "
              "eighty days. Dhanraj Bearings Ltd. v. Mohan Lal Kapoor, 2022:DHC:91234."),
}
EXHIBIT_B = {
    "tag": "Exhibit B · Misquoted Judgment",
    "status": "MISQUOTED_JUDGMENT",
    "citation": "Lalita Kumari v. Govt. of U.P., (2014) 2 SCC 1",
    "claim": "The police may refuse to register an FIR at their discretion even where the information "
             "discloses a cognizable offence.",
    "holding": "Registration of an FIR is mandatory under Section 154 CrPC if the information discloses "
               "a cognizable offence.",
    "outcome": "The judgment is real — and holds the opposite of what the draft claims.",
    "brief": ("The police may refuse to register an FIR at their discretion even where the information "
              "discloses a cognizable offence. Lalita Kumari v. Govt. of U.P., (2014) 2 SCC 1."),
}

PRICING_TIERS = [
    {"key": "single", "name": "Single Brief", "price": "₹49", "period": "one time",
     "features": ["Instant 1-brief vetting"]},
    {"key": "chamber", "name": "Chamber Monthly", "price": "₹599", "period": "/ month",
     "features": ["Up to 15 briefs"]},
    {"key": "senior", "name": "Senior Counsel", "price": "₹999", "period": "/ month",
     "features": ["Up to 30 briefs", "Priority queue"]},
]
PRICING_NOTE = ("Payments are not enabled yet: nothing is charged and no card details are collected. "
                "Contact us to be told when paid plans open.")

ABOUT_HEADLINE = "Built by a Litigator, for Litigators"
ABOUT_LITIGATOR = {
    "title": "The Litigator Behind CiteSafe",
    "text": ("7+ years of commercial litigation practice before the Delhi High Court and the Supreme Court "
             "of India. Built because citation verification requires deterministic grounding against "
             "canonical records, not probabilistic guessing."),
}
ABOUT_PRIVACY = {
    "title": "Zero-Retention Privilege",
    "text": ("CiteSafe is stateless: it does not log or store your drafts, and it does not train any model "
             "on them. To verify a citation, only its citation string and a short excerpt of the claimed "
             "proposition are sent to the AI model provider (Groq, or Google Gemini as a fallback) and to "
             "IndianKanoon / DuckDuckGo. For privileged matters, check that provider's data terms and use "
             "an API key with training on inputs disabled: free-tier terms may allow the provider to use "
             "inputs."),
}

CONTACT_FIELDS = [
    ("Email", "CITESAFE_SUPPORT_EMAIL"),
    ("Phone", "CITESAFE_SUPPORT_PHONE"),
    ("Chamber address", "CITESAFE_CHAMBER_ADDRESS"),
]
CONTACT_WARNING = ("Do not paste privileged material, briefs or client details into this form: "
                   "inquiries are stored so we can reply.")
