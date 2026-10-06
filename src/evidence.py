"""One place that decides what a search hit PROVES, and what to say when nothing is found.

A hit may only count as "the cited judgment" if the parties match its title, it was not decided after the
cited volume year, and its forum is compatible with the forum cited. A page that merely mentions the citation is
MENTION_ONLY and can never produce Verified Good Law or Authentic Record.
"""
import re
from typing import Dict, Optional

JUDGMENT_FULL_TEXT = "JUDGMENT_FULL_TEXT"   # an IndianKanoon judgment about this case
OFFICIAL_RECORD = "OFFICIAL_RECORD"         # a court portal / trusted reporter page titled with this case
MENTION_ONLY = "MENTION_ONLY"               # a page that mentions the citation but is not the judgment
NONE = "NONE"

FABRICATED = "FABRICATED"
NOT_CONFIRMED = "NOT_CONFIRMED"

_TRIBUNAL = re.compile(r"tribunal|appellate|\bcommission\b|redressal|\bboard\b|\bforum\b|\bcommittee\b|\bITAT\b|\bNCLT\b|"
                       r"\bNCLAT\b|\bCESTAT\b|\bCAT\b|\bSAT\b|\bDRT\b", re.I)
_TRIBUNAL_CITED = re.compile(r"tribunal|\bITAT\b|\bNCLT\b|\bNCLAT\b|\bCESTAT\b|\bCAT\b|\bSAT\b|\bITD\b|\bSOT\b|\bTTJ\b|"
                             r"commission", re.I)
_HC_CODES = {"del": "delhi", "bom": "bombay", "mad": "madras", "cal": "calcutta", "all": "allahabad", "kar": "karnataka",
             "ker": "kerala", "guj": "gujarat", "raj": "rajasthan", "pat": "patna", "p&h": "punjab", "mp": "madhya",
             "ori": "orissa", "gau": "gauhati", "hp": "himachal", "tel": "telangana", "ap": "andhra"}
_HC_NAMES = ("delhi", "bombay", "madras", "calcutta", "allahabad", "karnataka", "kerala", "gujarat", "rajasthan",
             "patna", "punjab", "madhya", "orissa", "gauhati", "himachal", "telangana", "andhra", "jharkhand",
             "chhattisgarh", "uttarakhand", "jammu", "sikkim", "manipur", "meghalaya", "tripura")


def forum_kind(text: Optional[str]) -> str:
    """'SC' | 'HC' | 'TRIBUNAL' | '' for a court / docsource / title string."""
    t = (text or "").lower()
    if "supreme court" in t:
        return "SC"
    if "high court" in t:
        return "HC"
    if _TRIBUNAL.search(text or ""):
        return "TRIBUNAL"
    return ""


def high_court_name(text: Optional[str]) -> str:
    t = (text or "").lower()
    if "high court" not in t:
        return ""
    return next((n for n in _HC_NAMES if n in t), "")


def cited_high_court(court: Optional[str], reporter: Optional[str]) -> str:
    """Which High Court a citation names: from the court string, else a code such as '(Del)' in the reporter."""
    name = high_court_name(court)
    if name:
        return name
    m = re.search(r"\(\s*([A-Za-z&]{2,4})\s*\)\s*\d*\s*$", reporter or "") or re.search(r"\(\s*([A-Za-z&]{2,4})\s*\)", reporter or "")
    return _HC_CODES.get(m.group(1).lower(), "") if m else ""


def forum_plausible(cited_court: Optional[str], reporter: Optional[str], hit_forum: Optional[str]) -> bool:
    """Can a hit from `hit_forum` be the judgment cited as (`cited_court`, `reporter`)? Unknown forum = no objection."""
    hit = forum_kind(hit_forum)
    if not hit:
        return True
    cited_text = f"{cited_court or ''} {reporter or ''}"
    if hit == "TRIBUNAL":
        return bool(_TRIBUNAL_CITED.search(cited_text))      # court reporters never cite tribunal orders
    cited = forum_kind(cited_court)
    if not cited:
        hc = cited_high_court(cited_court, reporter)
        cited = "HC" if hc else ""
    if not cited:
        return True
    if cited != hit:
        return False                                         # Supreme Court vs High Court are different judgments
    if cited == "HC":
        a, b = cited_high_court(cited_court, reporter), high_court_name(hit_forum)
        return not (a and b and a != b)
    return True


def classify_page(domain_class: str, about_case: bool) -> str:
    """Web result -> what it proves. `about_case` = the page TITLE names the cited parties (a snippet mention is not enough)."""
    if domain_class == "KANOON":
        return JUDGMENT_FULL_TEXT if about_case else MENTION_ONLY
    if domain_class in ("OFFICIAL", "TRUSTED"):
        return OFFICIAL_RECORD if about_case else MENTION_ONLY
    return MENTION_ONLY


def decide_missing(web_ran: bool, citation_kind: str, structural: bool) -> str:
    """Nothing was found anywhere. FABRICATED only when the web check ran too (or the format is impossible).

    citation_kind: 'open' (IndianKanoon indexes it), 'vendor' (SCC OnLine, MANU, ITR, Taxman...) or 'none'."""
    if structural:
        return FABRICATED
    if citation_kind == "none" or not web_ran:
        return NOT_CONFIRMED
    return FABRICATED


def evidence_block(cls: str, *, basis: Optional[str] = None, cited_court: Optional[str] = None,
                   hit_forum: Optional[str] = None, source: Optional[str] = None, from_cache: bool = False,
                   quotation_accuracy: Optional[str] = None, corroboration: Optional[Dict] = None) -> Dict[str, object]:
    """Why a decision was made, for the API, the PDF and scripts/probe.py."""
    return {"class": cls, "match_basis": basis, "cited_forum": cited_court, "found_forum": hit_forum, "source": source,
            "from_cache": from_cache, "quotation_accuracy": quotation_accuracy, "corroboration": corroboration}


_SEG_SPLIT = re.compile(r"\s+[-\u2013\u2014|]\s+")
_PARTY_SEG = re.compile(r"\s(?:vs?\.?|versus)\s", re.I)
UNVERIFIED_TAIL = (" The judgment text itself could not be retrieved, so what it held was not compared with your brief. "
                   "Confirm it against the official report before you rely on it.")


def forum_from_title(title: Optional[str]) -> Optional[str]:
    """The forum named after the parties in a title: 'Sunbeam Auto Ltd. - Income Tax Appellate Tribunal' -> that tribunal.
    Only short trailing segments that are not themselves a party pair count, so 'Commissioner Of Income Tax vs X' and
    'Foo - Board of Trustees vs Bar' are not mistaken for a tribunal."""
    for seg in _SEG_SPLIT.split(title or "")[1:]:
        seg = seg.strip()
        if seg and len(seg.split()) <= 8 and not _PARTY_SEG.search(f" {seg} ") and forum_kind(seg):
            return seg
    return None


def forum_from_text(text: Optional[str]) -> Optional[str]:
    """The court named in a judgment's own header ('IN THE INCOME TAX APPELLATE TRIBUNAL DELHI BENCH'), or None."""
    seen = 0
    for line in (text or "")[:2000].splitlines():
        line = line.strip()
        if not line:
            continue
        seen += 1
        if seen > 14:
            break
        if re.match(r"(?i)^(in the|before the|before hon)", line) and len(line) <= 140 and forum_kind(line):
            return line
    return None


def kanoon_lead_note(title: str) -> str:
    where = f"\u201c{title}\u201d" if title else "another judgment"
    return (f"This citation is referred to in {where} on IndianKanoon, which suggests it is a genuine reported decision."
            + UNVERIFIED_TAIL)


def judicial_mention_note(cor: Dict) -> str:
    """The note for an authority that no judgment text was found for, but which a court or tribunal order on IndianKanoon cites."""
    where = cor.get("court") or "a court"
    para = f", Para {cor['para']}" if cor.get("para") else ""
    return (f"This authority is cited by {where} in \u201c{cor.get('order_title') or 'an order'}\u201d{para}, which supports that it is a "
            "genuine reported decision. The judgment itself could not be found on IndianKanoon, so what it held was not "
            "compared with your brief. Confirm it against the official report before you rely on it.")
