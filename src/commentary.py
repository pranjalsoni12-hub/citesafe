"""Commentary links for one case: ONE search through the trusted legal sites, the first (up to) four results that really name the case. No
re-ranking by a model, no page fetch: what the search returns is what is listed, with its own title and URL. Fewer than four is fine."""
from typing import Callable, Dict, List, Optional
from urllib.parse import urlparse

import re

from src.acronyms import ACRONYMS
from src.fallback import PUBLISHERS, short_citation
from src.retriever import is_authority, split_parties, strip_corporate
from src.verifier import _norm_words, title_matches

MAX_RESULTS = 4
SITES = ("livelaw.in", "scconline.com", "barandbench.com", "mondaq.com", "taxmann.com")
QUERY_SITES = " OR ".join(f"site:{s}" for s in SITES)
_NAMES = {**PUBLISHERS, "mondaq.com": "Mondaq", "indiacorplaw.in": "IndiaCorpLaw"}
_LABEL = {"DEDICATED_CASE_ANALYSIS": "Case Analysis", "DOCTRINAL_COMMENTARY": "Doctrinal Analysis", "GENERAL_SURVEY": "Practice Note"}


_SUFFIX = {"pvt", "ltd", "private", "limited", "corp", "corporation", "co", "inc", "llp", "ors", "anr", "others", "another"}
_HONORIFIC = {"m/s", "messrs", "smt", "shri", "sri", "shree", "sh", "mr", "mrs", "ms", "dr", "prof", "the", "late", "kumari", "km", "hon'ble"}
_BRACKETS = re.compile(r"\([^)]*\)|\[[^\]]*\]")                       # (P), (Retd.), (In Liquidation), (Deceased), (HUF), (through LRs) ...
_REPRESENTED = re.compile(r"\b(?:through|thr\.?|thru|represented\s+by|rep\.?\s+by|by\s+its)\b.*$", re.I)


def clean_party(side: str) -> str:
    """The name a portal would print: procedural brackets, 'through ...' clauses, honorifics (M/s, Smt., Dr., The) and corporate suffixes (Pvt, Ltd,
    Co, Inc, Ors ...) are removed wherever they stand; the rest, including a name's own 'and', is kept."""
    text = _REPRESENTED.sub("", _BRACKETS.sub(" ", side or "")).replace(",", " ")
    words = text.split()
    while words and words[0].strip(".,").lower() in _HONORIFIC:
        words.pop(0)
    kept = [w for w in words if w.strip(".,&").lower() not in _SUFFIX and w not in {"&", "and"} or (w == "and" and 0 < words.index(w) < len(words) - 1)]
    while kept and kept[-1].lower() in ("&", "and"):
        kept.pop()
    while kept and kept[0].lower() in ("&", "and"):
        kept.pop(0)
    return " ".join(kept).strip(" ,;")


def _year_of(reporter: str) -> str:
    m = re.search(r"\b(1[89]\d{2}|20\d{2})\b", reporter or "")
    return m.group(1) if m else ""


def build_query(case_name: str, reporter: Optional[str] = None) -> str:
    """The distinctive party, quoted, on the trusted sites ('Boghara Polyfab' (site:... OR ...)), so portals that abbreviate or reorder a title still
    match. Two institutional parties name no particular case: the unquoted title plus the report citation (else the year) is searched instead."""
    parts = [clean_party(x) for x in split_parties(case_name)] or [clean_party(case_name)]
    distinctive = [clean_party(x) for x in split_parties(case_name) if _distinctive_side(x)]
    if distinctive:
        return f'"{distinctive[0]}" ({QUERY_SITES})'
    title = " v. ".join(p for p in parts if p) or case_name
    extra = short_citation(reporter) if reporter else ""
    extra = extra or _year_of(reporter or "")
    return " ".join(x for x in (title, extra) if x) + f" ({QUERY_SITES})"


def _host(url: str) -> str:
    host = (urlparse(url or "").netloc or "").lower()
    return host[4:] if host.startswith("www.") else host


def _publisher(url: str) -> str:
    host = _host(url)
    return next((name for dom, name in _NAMES.items() if host == dom or host.endswith("." + dom)), "")


def _words(text: str) -> List[str]:
    """Significant words: alphabetic, three letters or more (a short private name such as TVS or GVK is still a name); numbers and initials are not."""
    return [w for w in _norm_words(text).split() if len(w) >= 3 and w.isalpha()]


_STATES = {"andhra", "pradesh", "arunachal", "assam", "bihar", "chhattisgarh", "goa", "gujarat", "haryana", "himachal", "jharkhand", "karnataka", "kerala",
           "madhya", "maharashtra", "manipur", "meghalaya", "mizoram", "nagaland", "odisha", "orissa", "punjab", "rajasthan", "sikkim", "tamil", "nadu",
           "telangana", "tripura", "uttar", "uttarakhand", "bengal", "delhi", "kashmir", "ladakh", "puducherry", "chandigarh"}
_COMMON = {"national", "insurance", "state", "union", "india", "indian", "bank", "company", "corporation", "commissioner", "board", "authority",
           "government", "income", "general", "public", "limited", "revenue", "central", "municipal", "development", "commissioner", "secretary",
           "tax", "excise", "customs", "tribunal", "court", "police", "railway", "railways", "ministry", "department", "district", "collector"} | _STATES
# generic business nouns and procedural words: they describe a kind of party or proceeding, they do not identify one
_COMMON |= {"constructions", "construction", "traders", "trading", "enterprises", "enterprise", "industries", "industry", "brothers", "sons", "builders",
            "associates", "developers", "infrastructure", "projects", "engineers", "engineering", "contractors", "services", "solutions", "systems", "works",
            "agencies", "exports", "imports", "products", "foods", "motors", "motor", "steel", "steels", "textiles", "pharma", "chemicals", "and", "the", "for",
            "petition", "writ", "suo", "motu", "reference", "matter", "application", "appeal", "suit", "case", "civil", "criminal", "the", "ors"}


def _sides(case_name: str) -> List[List[str]]:
    """Each distinctive side's significant words. Authority sides ('Union of India') and sides made only of common legal-company or business
    vocabulary name no particular case and are left out."""
    return [_words(clean_party(x)) for x in split_parties(case_name) if _distinctive_side(x)]


def _known_acronym(side: str) -> bool:
    """An institution written as a known acronym (CIT, PCIT, UOI ...), from the engine's own acronym table, not a private party that happens to be short."""
    return re.sub(r"[^a-z ]", "", clean_party(side).lower()).strip() in ACRONYMS


def _distinctive_side(side: str) -> bool:
    words = _words(clean_party(side))
    return bool(words) and not _known_acronym(side) and not is_authority(clean_party(side) or side) and not all(w in _COMMON for w in words)


def _named(side: List[str], words: set) -> bool:
    """The side's words are all there, and at least one of them is not common legal-company vocabulary."""
    return all(w in words for w in side) and any(w not in _COMMON for w in side)


_CACHE: Dict[str, List[Dict]] = {}   # one search per case per process (successful searches only)


def cache_key(case_name: str, reporter: str = "") -> str:
    return "".join(ch for ch in f"{case_name}{reporter or ''}".lower() if ch.isalnum())


def add_commentary(v: Dict, web_search: Callable[[str], List[Dict]]) -> Dict:
    """Embed the commentary links into the card payload (`analysis.external_resources`): ONE search for the case (cached), up to four results
    that name it. Eager and silent: any failure leaves the card without links and never touches the verdict. Returns `v`."""
    name = (v.get("case_name") or "").strip()
    a = v.get("analysis")
    if not name or not isinstance(a, dict) or v.get("verdict") == "FABRICATED_PRECEDENT":
        return v
    ext = a.setdefault("external_resources", {})
    key = cache_key(name, v.get("reporter") or v.get("citation") or "")
    try:
        found = _CACHE.get(key)
        if found is None:
            found = find_commentary(name, web_search, v.get("reporter") or v.get("citation") or None)
            _CACHE[key] = found
        kept = [{k: x for k, x in r.items() if k != "snippet"} for r in found if on_subject(r, v.get("claim") or "")]
        for i, r in enumerate(kept, start=1):
            r["rank"] = i
        ext["commentary_and_analysis"] = kept
        ext["commentary_status"] = "ok" if kept else "none_found"
    except Exception:   # an outage is not an empty answer: nothing is shown, nothing is claimed
        ext["commentary_and_analysis"] = []
        ext["commentary_status"] = "unavailable"
    return v


def on_subject(result: Dict, claim: str) -> bool:
    """A page about the case must ALSO be about the brief's legal point (2026-10-24: a party name alone pulled M&A deals and celebrity suits):
    at least two of the claim's subject words (one, when the claim has fewer than three) in its title or snippet, or a section the claim cites."""
    from src.extractor import extract_sections
    from src.verifier import _stems, distinctive_terms
    text = f"{result.get('title') or ''} {result.get('snippet') or ''}"
    terms = _stems(" ".join(distinctive_terms(claim)))
    if not terms:
        return False
    if any(re.search(rf"\b(?:section|sec\.?|s\.)\s*{re.escape(sec.split()[-1])}\b", text, re.I) for sec in extract_sections(claim)):
        return True
    need = 2 if len(terms) >= 3 else 1
    return len(terms & _stems(text)) >= need


def _all_names(case_name: str, words: set) -> bool:
    """Every significant word of BOTH parties is present (strict: 'State of Bihar' never passes for 'State of Rajasthan')."""
    sides = [_words(clean_party(x)) for x in split_parties(case_name)]
    return bool(sides) and all(sd and all(w in words for w in sd) for sd in sides)


def _in_context(sides_all: List[List[str]], words: set, core: str, text: str) -> bool:
    """A page that names the distinctive party is about THIS case only if it also shows the other party in full (or the report citation).
    A single-party name ('Re: Something') has no other side to look for."""
    if len(sides_all) < 2:
        return True
    if core and core in re.sub(r"[^a-z0-9]", "", text.lower()):
        return True
    present = [all(w in words for w in sd) for sd in sides_all]
    return sum(present) >= 2


def _cite_core(reporter: Optional[str]) -> str:
    return re.sub(r"[^a-z0-9]", "", short_citation(reporter).lower()) if reporter else ""


def find_commentary(case_name: str, web_search: Callable[[str], List[Dict]], reporter: Optional[str] = None) -> List[Dict]:
    """[{rank, source_name, title, url, relevance_type, badge_label}] from one search call. What is sent is loose (see build_query); what is
    kept is strict: the distinctive party must be named, or, for two institutional parties, the report citation AND both names."""
    sides = _sides(case_name)
    # an institution written as an acronym (CIT, NHAI) is printed in full or in short by different portals, so it cannot be required to appear
    sides_all = [w for w in (_words(clean_party(x)) for x in split_parties(case_name) if not _known_acronym(x)) if w]
    core = _cite_core(reporter)
    institutional = not sides
    out: List[Dict] = []
    seen = set()
    for res in web_search(build_query(case_name, reporter)) or []:
        url = res.get("href") or res.get("url") or ""
        title = (res.get("title") or "").strip()
        name = _publisher(url)
        if not (url and title and name) or url in seen:
            continue
        snippet = res.get("body") or res.get("snippet") or ""
        tw, sw = set(_words(title)), set(_words(snippet))
        if not institutional and not _in_context(sides_all, tw | sw, core, f"{title} {snippet}"):
            continue   # the party name alone is not enough (a dealer, a politician): the other party or the report citation must be there too
        if institutional:   # only the citation can show a page is about THIS case; the two names must match as well
            squashed = re.sub(r"[^a-z0-9]", "", f"{title} {snippet}".lower())
            if not core or core not in squashed:
                continue
            if _all_names(case_name, tw) and core in re.sub(r"[^a-z0-9]", "", title.lower()):
                kind = "DEDICATED_CASE_ANALYSIS"
            elif _all_names(case_name, tw | sw):
                kind = "GENERAL_SURVEY"
            else:
                continue
        elif all(all(w in tw for w in sd) for sd in sides) and any(_named(sd, tw) for sd in sides) and title_matches(case_name, title):
            kind = "DEDICATED_CASE_ANALYSIS"        # the distinctive party and the whole case name are in the title
        elif any(_named(sd, tw) for sd in sides):
            kind = "DOCTRINAL_COMMENTARY"           # one named party is in the title
        elif any(_named(sd, sw) for sd in sides):
            kind = "GENERAL_SURVEY"                 # only the snippet names it
        else:
            continue
        seen.add(url)
        out.append({"rank": len(out) + 1, "source_name": name, "title": title, "url": url, "relevance_type": kind, "badge_label": _LABEL[kind],
                    "snippet": snippet})   # kept for the per-card subject test; never shown
        if len(out) == MAX_RESULTS:
            break
    return out
