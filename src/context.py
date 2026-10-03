"""Name a 'naked' citation from its surroundings.

Counsel often writes 'as laid down by the Delhi High Court in Sunbeam Auto' in one paragraph and puts
'(2011) 332 ITR 167 (Del)' in a later sentence or a footnote. When no 'A v. B' stands in front of a citation we
look at the three sentences either side (or the sentence carrying its [n] footnote marker) for the party name.
The result is a best-effort link, always reported with name_source = "context".
"""
import re
from typing import List, Optional, Tuple

from src.extractor import _BOUNDARY, _PARTY, _find_matches, _mask

_NAME_TOKEN = r"[A-Z][\w.&'’\-]*"
_NAME = rf"{_NAME_TOKEN}(?:\s+(?:{_NAME_TOKEN}|of|and|&)){{0,5}}"
_FULL = re.compile(rf"(?P<p1>{_PARTY})\s+(?:v\.?|vs\.?|versus)\s+(?P<p2>{_PARTY})")
_INTRO = re.compile(
    r"(?:\bin\b|\bof\b|case\s+of|decision\s+in|judgment\s+in|laid\s+down\s+in|held\s+in|decided\s+in|"
    r"relied\s+(?:up)?on|referred\s+to\s+in|ratio\s+in)\s+(?:the\s+)?(?:Hon.ble\s+)?"
    rf"(?:(?:Supreme|[A-Z][a-z]+(?:\s+[A-Z][a-z]+)?)\s+(?:High\s+)?Court\s+(?:in|of)\s+)?(?P<name>{_NAME})")
_DENY_FIRST = {"section", "sections", "article", "articles", "court", "high", "supreme", "hon", "honble", "the", "act",
               "order", "rule", "rules", "chapter", "clause", "para", "paragraph", "india", "indian", "tribunal",
               "bench", "learned", "counsel", "petitioner", "respondent", "appellant", "see", "also", "this", "that"}


def _clean_name(name: str, min_len: int = 4) -> Optional[str]:
    name = name.strip(" ,.;:()")
    toks = name.split()
    while toks and toks[-1].lower() in {"of", "and", "&", "the"}:
        toks.pop()
    if not toks or toks[0].lower().strip(".") in _DENY_FIRST or len(" ".join(toks)) < min_len:
        return None
    return " ".join(toks)


def _sentences(text: str) -> List[Tuple[int, int]]:
    masked = _mask(text, _find_matches(text))
    bounds = [0] + [m.end() for m in _BOUNDARY.finditer(masked)] + [len(text)]
    return [(bounds[i], bounds[i + 1]) for i in range(len(bounds) - 1) if bounds[i + 1] > bounds[i]]


def _footnote_marker_sentence(text: str, s: int, sents: List[Tuple[int, int]]) -> Optional[Tuple[int, int]]:
    """If the citation opens a footnote line ('12. (2011) 332 ITR 167'), the sentence holding its [12] marker."""
    line_start = text.rfind("\n", 0, s) + 1
    m = re.fullmatch(r"\s*(\d{1,3})[.)]\s*", text[line_start:s])
    if not m:
        return None
    marker = re.search(rf"\[{m.group(1)}\]|\^{m.group(1)}\b", text[:line_start])
    if not marker:
        return None
    return next(((a, b) for a, b in sents if a <= marker.start() < b), None)


def _from_span(text: str, lo: int, hi: int, before_only_until: Optional[int] = None) -> Optional[str]:
    chunk = text[lo:hi]
    limit = (before_only_until - lo) if before_only_until is not None else len(chunk)
    candidates: List[Tuple[int, str]] = []
    for m in _FULL.finditer(chunk):
        p1, p2 = _clean_name(m.group("p1"), 2), _clean_name(m.group("p2"), 2)  # 'CIT', 'UOI' are real parties
        if p1 and p2:
            candidates.append((m.end(), f"{p1} v. {p2}"))
    for m in _INTRO.finditer(chunk):
        name = _clean_name(m.group("name"))
        if name:
            candidates.append((m.end(), name))
    before = [c for c in candidates if c[0] <= limit]
    pool = before or candidates
    return max(pool, key=lambda c: c[0])[1] if before else (min(pool, key=lambda c: c[0])[1] if pool else None)


def context_name(text: str, s: int, e: int, radius: int = 3) -> Optional[str]:
    """Best-effort party name for the citation at text[s:e], or None."""
    sents = _sentences(text)
    idx = next((i for i, (a, b) in enumerate(sents) if a <= s < b), None)
    if idx is None:
        return None
    fn = _footnote_marker_sentence(text, s, sents)
    if fn is not None:
        k = sents.index(fn)
        lo, hi = sents[max(0, k - 1)][0], sents[min(len(sents) - 1, k + 1)][1]
        return _from_span(text, lo, hi)
    lo = sents[max(0, idx - radius)][0]
    hi = sents[min(len(sents) - 1, idx + radius)][1]
    return _from_span(text, lo, hi, before_only_until=s)
