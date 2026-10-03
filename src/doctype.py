"""Document category and subject area.

CATEGORY_A_PLEADING: a petition, appeal, plaint, written statement or written submissions: facts, grounds, prayer.
CATEGORY_B_COMPILATION: a standalone compilation / list of authorities (a table of cases and extracts) with no
pleading of its own. Without the pleading there is no stated proposition to test, so "Misquoted" cannot be judged:
the pipeline pauses and asks the user for the brief (human in the loop).
"""
import re
from typing import Any, Dict, List

from src.documents import Document

CATEGORY_A = "CATEGORY_A_PLEADING"
CATEGORY_B = "CATEGORY_B_COMPILATION"

_STRONG = [  # a pleading says these things; a compilation of judgments does not
    r"\bprayer\b", r"most\s+respectfully", r"\bshoweth\b", r"\bit\s+is\s+(?:therefore\s+)?(?:most\s+)?(?:humbly\s+)?prayed\b",
    r"^\s*in\s+the\s+(?:hon.ble\s+)?(?:high|supreme)?\s*court\b", r"\bwrit\s+petition\b", r"\bsynopsis\b",
    r"\blist\s+of\s+dates\b", r"\bgrounds?\s+(?:of\s+(?:appeal|challenge)|for\s+challenge)?\b\s*[:\n]",
    r"\bwritten\s+(?:statement|submissions?)\b", r"\bplaint\b", r"\bmemo\s+of\s+(?:parties|appeal)\b",
    r"\bfacts?\s+of\s+the\s+case\b", r"\bcivil\s+appeal\b", r"\bspecial\s+leave\s+petition\b",
]
_COMPILATION = re.compile(r"(?i)\b(compilation\s+of\s+(?:judgments?|authorities|case\s*laws?)|list\s+of\s+authorities|"
                          r"book\s+of\s+authorities|table\s+of\s+authorities|index\s+of\s+judgments?)\b")

_SUBJECTS = [  # (label, regex), most specific first
    ("Income Tax", r"income[\s-]*tax|assessment\s+year|\bitat\b|\bpcit\b|\bcit\b|section\s+(?:143|147|148|153|263|271)\b|\bitr\b"),
    ("Indirect Tax", r"\bgst\b|central\s+excise|service\s+tax|\bcustoms\b|\bcestat\b|\bcgst\b"),
    ("Commercial Arbitration", r"\barbitrat\w*|\barbitral\b|\bconciliation\b"),
    ("Company Law / Insolvency", r"\bibc\b|insolvency|\bnclt\b|\bnclat\b|companies\s+act"),
    ("Intellectual Property", r"trade\s*mark|\bcopyright\b|\bpatent\b|passing\s*off"),
    ("Criminal", r"\bbail\b|\bfir\b|\bcrpc\b|\bbnss\b|\bipc\b|\bbns\b|cognizable|anticipatory|\bquash"),
    ("Constitutional", r"\bwrit\b|article\s*(?:14|19|21|32|226)\b|fundamental\s+right|mandamus|certiorari"),
    ("Family", r"divorce|maintenance|custody|hindu\s+marriage|talaq"),
    ("Commercial", r"commercial\s+(?:court|suit)|specific\s+performance|breach\s+of\s+contract|\bsarfaesi\b"),
    ("Civil", r"\bcpc\b|injunction|specific\s+relief|title\s+suit|\bpartition\b|tenan|\bplaint\b"),
]


def subject_area(text: str) -> str:
    low = (text or "").lower()
    for label, pattern in _SUBJECTS:
        if re.search(pattern, low):
            return label
    return "General"


def pleading_markers(text: str) -> List[str]:
    head = text[:40000]  # a pleading announces itself early and ends with a prayer
    tail = text[-12000:]
    found = []
    for pat in _STRONG:
        if re.search(pat, head, re.I | re.M) or re.search(pat, tail, re.I | re.M):
            found.append(pat)
    return found


def classify(doc: Document, hierarchy: str, total_authorities: int) -> Dict[str, Any]:
    """Category of the document. A compilation = a recognised table of authorities and no pleading markers;
    everything else (pasted narrative, briefs, a pleading that also carries a table) is a pleading."""
    text = doc.text
    markers = pleading_markers(text)
    compilation_like = hierarchy == "toa" and not markers
    declared = bool(_COMPILATION.search(text[:6000]))
    category = CATEGORY_B if compilation_like or (declared and not markers and hierarchy == "toa") else CATEGORY_A
    return {
        "document_type": category,
        "hitl_status": "NONE",
        "primary_subject_area": subject_area(text),
        "total_authorities_detected": total_authorities,
        "signals": {"pleading_markers": len(markers), "table_of_authorities": hierarchy == "toa",
                    "declared_compilation": declared},
    }
