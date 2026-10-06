"""Citing-document pivot.

A citation query on IndianKanoon often returns only the ORDERS THAT CITE the authority (tribunal orders, later High Court
judgments), never the judgment itself. Those orders still tell us exactly what the authority is: they print it as
'CIT v. Amitabh Bachchan, (2016) 384 ITR 200 (SC)'. This module finds those orders, reads the party pair that sits
immediately before the citation string (never a truncated or distant name), and hands it back so the caller can query
IndianKanoon again for the judgment under its real title. If the judgment truly is not indexed, the best citing order is
returned as corroboration: a judicial mention, which is a semi-verified record, never a verification.
"""
import re
from typing import Callable, Dict, List, Optional

from src.compilation import _location
from src.fallback import _citation_regex, _norm, pair_before
from src.retriever import build_citation_query, citation_variants, parse_results

MAX_ORDERS = 3          # citing orders read per citation (each may cost one document fetch)
MAX_HITS_SCANNED = 6


def _first_match(variants: List[str], text: str):
    for v in variants:
        m = _citation_regex(v).search(text)
        if m:
            return m
    return None


def _window(blob: str, start: int, end: int) -> str:
    """The sentence-sized stretch of text around the citation, trimmed to whole words."""
    lo, hi = max(0, start - 220), min(len(blob), end + 160)
    piece = blob[lo:hi]
    if lo:
        piece = piece.split(" ", 1)[-1]
    if hi < len(blob):
        piece = piece.rsplit(" ", 1)[0]
    return piece.strip()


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
        text = h.get("snippet") or ""
        if not _first_match(variants, re.sub(r"\s+", " ", text)):
            try:
                text = fetch_fn(h["url"]) or ""
            except Exception:
                continue
        blob = re.sub(r"\s+", " ", text)
        m = _first_match(variants, blob)
        if not m:
            continue   # an order that does not print the citation says nothing about it
        raw = _first_match(variants, text)
        loc = _location(text, [(1, 0, len(text))], raw.start(), numbered=True) if raw else {}
        out.append({"url": h["url"], "title": h["title"], "docsource": h.get("docsource"),
                    "name": pair_before(blob, m.start()), "quote": _window(blob, m.start(), m.end()),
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
    return {"court": o.get("docsource"), "order_title": o["title"], "url": o["url"], "para": o.get("para"),
            "line": o.get("line"), "quote": o.get("quote")}
