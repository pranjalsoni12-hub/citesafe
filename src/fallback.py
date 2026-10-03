"""Self-healing step for a citation IndianKanoon could not find: look it up on court portals and legal digests
before anyone calls it Fabricated.

Order: a domain-restricted web search; an indiankanoon.org/doc/<id>/ link -> the full judgment (verified as
normal); an official portal or trusted reporter -> re-query IndianKanoon by clean title -> else AUTHENTIC_RECORD
with the source link; any other site -> UNVERIFIED_REFERENCE. A result only counts if it names the cited parties
and carries the citation string or year, so an unrelated page can never make a made-up case look real.
"""
import re
from typing import Callable, Dict, List, Optional, Tuple
from urllib.parse import urlparse

from src import evidence
from src.acronyms import expand_name
from src.retriever import citation_variants, parse_results
from src.verifier import title_matches

SITES = "site:indiankanoon.org OR site:sci.gov.in OR site:livelaw.in OR site:scconline.com"
NAKED_SITES = "site:indiankanoon.org OR site:sci.gov.in OR site:livelaw.in"
AUTHENTIC_NOTE = ("Authentic judicial authority verified in court records/digests; full transcript unindexed on "
                  "Kanoon for automated line-by-line quote check.")
_UNVERIFIED_TAIL = (" The judgment text itself could not be retrieved, so what it held was not compared with your brief. "
                    "Confirm it against the official report before you rely on it.")
UNVERIFIED_NOTE = "This citation was found on the web." + _UNVERIFIED_TAIL


def unverified_note(url: str, page_title: str = "") -> str:
    """Why an Unverified Reference is still a lead worth trusting, and exactly what was and was not checked."""
    if classify(url) == "KANOON":
        where = f"\u201c{page_title}\u201d" if page_title else "another judgment"
        return (f"This citation is referred to in {where} on IndianKanoon, which suggests it is a genuine reported "
                "decision." + _UNVERIFIED_TAIL)
    host = domain_of(url)
    return (f"This citation appears on {host or 'a web page'}, which is not an official court record, so it is a lead "
            "rather than a confirmation." + _UNVERIFIED_TAIL)

_OFFICIAL = ("sci.gov.in", "nic.in", "ecourts.gov.in", "gov.in")           # court portals
_TRUSTED = ("livelaw.in", "scconline.com", "barandbench.com", "verdictum.in", "indiankanoon.org")  # reporters/digests
_DOC_ID = re.compile(r"indiankanoon\.org/doc/(\d+)", re.I)
_TITLE_TAIL = re.compile(r"\s*[-|–—:]\s*(Indian Kanoon|LiveLaw|SCC Online|Supreme Court of India|Bar & Bench|Verdictum).*$", re.I)
_ON_DATE = re.compile(r"\s+on\s+\d{1,2}\s+\w+,?\s+\d{4}\s*$", re.I)


def domain_of(url: str) -> str:
    host = (urlparse(url or "").netloc or "").lower()
    return host[4:] if host.startswith("www.") else host


def _ends(host: str, suffixes) -> bool:
    return any(host == s or host.endswith("." + s) for s in suffixes)


def classify(url: str) -> str:
    """KANOON | OFFICIAL | TRUSTED | OTHER"""
    host = domain_of(url)
    if _ends(host, ("indiankanoon.org",)):
        return "KANOON"
    if _ends(host, _OFFICIAL):
        return "OFFICIAL"
    if _ends(host, _TRUSTED):
        return "TRUSTED"
    return "OTHER"


def build_query(case_name: str, citation: str) -> str:
    """The domain-restricted query: named case = parties + citation; naked citation = citation + court words."""
    if case_name:
        return f'"{case_name.strip()}" "{citation}" {SITES}'
    return f'"{citation}" ("Supreme Court" OR "High Court" OR "SCC") {NAKED_SITES}'


def clean_title(title: str, case_name: str = "") -> str:
    t = _TITLE_TAIL.sub("", (title or "").strip())
    t = _ON_DATE.sub("", t)
    t = re.sub(r"\s+", " ", t).strip(" -|:")
    return t if len(t) >= 6 else (case_name or t)


def _norm(s: str) -> str:
    return re.sub(r"\W+", "", (s or "").lower())


def relevant(result: Dict, case_name: str, variants: List[str], year: Optional[int]) -> bool:
    """The page is about THIS case: parties match, and the citation string (or at least its year) appears."""
    title = result.get("title") or ""
    body = result.get("body") or result.get("snippet") or ""
    blob = f"{title} {body}"
    nb = _norm(blob)
    cited = any(_norm(v) and _norm(v) in nb for v in variants)
    if case_name:
        if not title_matches(case_name, title) and not title_matches(case_name, blob[:400]):
            return False
        return cited or bool(year and str(year) in blob)
    return cited  # a naked citation must appear literally


def _shown(case_name: str, page_title: str) -> str:
    """The case name to show: the page's title only when it is about this case, else the brief's own name
    (a page that merely mentions the case, such as a tribunal order citing it, must not rename it)."""
    return page_title if (not case_name or title_matches(case_name, page_title)) else case_name


def resolve(case_name: str, reporter: Optional[str], year: Optional[int],
            web_search: Callable[[str], List[Dict]],
            kanoon_title_search: Callable[[str], List[Dict]],
            accept: Optional[Callable[[Dict], bool]] = None) -> Optional[Tuple[str, Dict]]:
    """('kanoon', hit) | ('authentic', info) | ('unverified', info) | None.

    `web_search(query)` returns raw web results ({href, title, body}); `kanoon_title_search(query)` is the
    IndianKanoon search used for the title re-query. SearchUnavailable from web_search propagates (an outage is
    not evidence of absence)."""
    variants = citation_variants(reporter)
    if not variants and not case_name:
        return None
    queries = [build_query(case_name, v) for v in (variants or [""])[:2] if v or case_name]
    results: List[Dict] = []
    for q in queries:
        results = web_search(q) or []
        if results:
            break
    relevant_hits = [r for r in results if relevant(r, case_name, variants, year)]

    def about(r: Dict) -> bool:
        """Is the page TITLED with this case? A page whose snippet merely mentions it proves nothing more than a mention."""
        title = clean_title(r.get("title") or "", case_name)
        if case_name:
            return title_matches(case_name, title)
        return any(_norm(v) and _norm(v) in _norm(r.get("title") or "") for v in variants)

    def kind_of(r: Dict) -> str:
        return evidence.classify_page(classify(r.get("href") or r.get("url") or ""), about(r))

    # 1. an indiankanoon.org document titled with this case: the full judgment, verified as normal
    for r in relevant_hits:
        m = _DOC_ID.search(r.get("href") or r.get("url") or "")
        if m and kind_of(r) == evidence.JUDGMENT_FULL_TEXT:
            hit = parse_results([{**r, "href": f"https://indiankanoon.org/doc/{m.group(1)}/"}])
            if hit and (accept is None or accept(hit[0])):
                return "kanoon", hit[0]

    # 2. court portals and trusted reporters titled with this case: take the clean title back to IndianKanoon
    official = [r for r in relevant_hits if kind_of(r) == evidence.OFFICIAL_RECORD]
    for r in official[:2]:
        name = clean_title(r.get("title") or "", case_name)
        for hit in parse_results(kanoon_title_search(f'title: "{name}"') or []):
            if accept is None or accept(hit):
                return "kanoon", hit
    if official:
        r = official[0]
        url = r.get("href") or r.get("url") or ""
        return "authentic", {"source_url": url, "title": clean_title(r.get("title") or "", case_name),
                             "domain": domain_of(url), "note": AUTHENTIC_NOTE}

    # 3. everything else that mentions this citation is a lead, never a confirmation
    if relevant_hits:
        r = relevant_hits[0]
        url = r.get("href") or r.get("url") or ""
        page = clean_title(r.get("title") or "", case_name)
        mention = page if (page and not about(r)) else ""
        return "unverified", {"source_url": url, "title": case_name or page, "domain": domain_of(url),
                              "note": unverified_note(url, mention)}
    return None
