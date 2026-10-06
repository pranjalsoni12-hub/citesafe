"""Citing-document pivot.

A citation query on IndianKanoon often returns only the ORDERS THAT CITE the authority (tribunal orders, later High Court
judgments), never the judgment itself. Those orders still tell us exactly what the authority is: they print it as
'CIT v. Amitabh Bachchan, (2016) 384 ITR 200 (SC)'. This module finds those orders, reads the party pair that sits
immediately before the citation string (never a truncated or distant name), and hands it back so the caller can query
IndianKanoon again for the judgment under its real title. If the judgment truly is not indexed, the best citing order is
returned as corroboration: a judicial mention, which is a semi-verified record, never a verification.
"""
import re
from urllib.parse import quote as _urlquote
from typing import Callable, Dict, List, Optional

from src.compilation import _NUMBERED_LINE, _location
from src.fallback import _citation_regex, _norm, pair_before, short_citation
from src.retriever import build_citation_query, citation_variants, paragraph_anchor, parse_results

MAX_ORDERS = 3          # citing orders read per citation (each may cost one document fetch)
MAX_HITS_SCANNED = 6


def _first_match(variants: List[str], text: str):
    for v in variants:
        m = _citation_regex(v).search(text)
        if m:
            return m
    return None


_ON_DATE = re.compile(r"\s+on\s+(\d{1,2})\s+([A-Za-z]+),?\s+(\d{4})\s*$")


def split_title(title: str):
    """'Income Tax Officer vs Dg Housing Projects Ltd on 1 March, 2012' -> ('Income Tax Officer vs Dg Housing Projects Ltd', '1 March 2012')."""
    m = _ON_DATE.search(title or "")
    if not m:
        return (title or "").strip(), None
    return title[:m.start()].strip(), f"{int(m.group(1))} {m.group(2)} {m.group(3)}"


def _context(text: str, start: int, end: int) -> str:
    """The order's own paragraph around the citation: from the paragraph's printed number (when within ~450 characters) to ~200
    characters after the citation, on whole words, with an ellipsis where it is cut."""
    marks = [m for m in _NUMBERED_LINE.finditer(text[:start]) if start - m.end() <= 450]
    lo = marks[-1].end() if marks else max(0, start - 220)
    nxt = _NUMBERED_LINE.search(text, end)   # never run on into the next numbered paragraph
    hi = min(len(text), end + 200, nxt.start() if nxt else len(text))
    piece = re.sub(r"\s+", " ", text[lo:hi]).strip()
    if not marks and lo:
        piece = "\u2026 " + piece.split(" ", 1)[-1]
    if hi < len(text) and not (nxt and hi == nxt.start()):
        piece = piece.rsplit(" ", 1)[0] + " \u2026"
    return piece


def find_citing_orders(reporter: Optional[str], search_fn: Callable[[str], List[Dict]],
                       fetch_fn: Callable[[Optional[str]], Optional[str]]) -> List[Dict]:
    """Orders on IndianKanoon that print this citation, each with the party pair written before it (or None) and where in the
    order it sits. SearchUnavailable from the search propagates; a document that cannot be fetched is skipped."""
    variants = citation_variants(reporter)
    if not variants:
        return []
    out: List[Dict] = []
    for h in parse_results(search_fn(build_citation_query(variants[0])) or [])[:MAX_HITS_SCANNED]:
        if len(out) >= MAX_ORDERS:
            break
        try:   # the whole order, never the search fragment: paragraph numbers and anchors come from the full text
            text = fetch_fn(h["url"]) or ""
        except Exception:
            text = ""
        if not text:
            text = h.get("snippet") or ""
        blob = re.sub(r"\s+", " ", text)
        m = _first_match(variants, blob)
        if not m:
            continue   # an order that does not print the citation says nothing about it
        raw = _first_match(variants, text)
        loc = _location(text, [(1, 0, len(text))], raw.start(), numbered=True) if raw else {}
        anchor = next((a for a in (paragraph_anchor(h["url"], _citation_regex(v)) for v in variants) if a), "")
        core = short_citation(reporter)
        link = h["url"] + (anchor or (f"#:~:text={_urlquote(core)}" if core else ""))   # a real paragraph element, else scroll to the citation itself
        title, date = split_title(h["title"])
        out.append({"url": h["url"], "link": link, "title": title, "decision_date": date, "docsource": h.get("docsource"),
                    "name": pair_before(blob, m.start()), "quote": _context(text, raw.start(), raw.end()) if raw else "",
                    "para": loc.get("para"), "line": loc.get("line")})
    return out


def top_pair(orders: List[Dict]) -> Optional[str]:
    """The party pair most citing orders agree on (ties: the first seen)."""
    votes: Dict[str, List] = {}
    for o in orders:
        if o.get("name"):
            votes.setdefault(_norm(o["name"]), [o["name"], 0])[1] += 1
    return max(votes.values(), key=lambda v: v[1])[0] if votes else None


def corroboration(orders: List[Dict], pair: Optional[str] = None) -> Optional[Dict]:
    """The citing order to show as corroboration: one that names the pair when there is one, else the first."""
    if not orders:
        return None
    o = next((x for x in orders if pair and x.get("name") and _norm(x["name"]) == _norm(pair)), orders[0])
    return {"court": o.get("docsource"), "order_title": o["title"], "decision_date": o.get("decision_date"), "url": o["url"],
            "link": o.get("link") or o["url"], "para": o.get("para"), "line": o.get("line"), "quote": o.get("quote")}
