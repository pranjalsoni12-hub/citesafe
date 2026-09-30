"""Citation extraction: regex-first, Gemini Flash structured-output fallback."""
import json
import re
from typing import List, Optional, Tuple

from pydantic import BaseModel, ValidationError

from src.llm import get_client, model_name
from src.resilience import retry_call
from src.types import RawCitation

SC_NAME = "Supreme Court of India"

_COURT_CODES = {
    "sc": SC_NAME,
    "del": "Delhi High Court", "delhi": "Delhi High Court",
    "bom": "Bombay High Court", "bombay": "Bombay High Court",
    "cal": "Calcutta High Court", "calcutta": "Calcutta High Court",
    "mad": "Madras High Court", "madras": "Madras High Court",
    "kar": "Karnataka High Court", "karnataka": "Karnataka High Court",
    "ker": "Kerala High Court", "kerala": "Kerala High Court",
    "all": "Allahabad High Court", "allahabad": "Allahabad High Court",
    "pat": "Patna High Court", "patna": "Patna High Court",
    "guj": "Gujarat High Court", "gujarat": "Gujarat High Court",
    "raj": "Rajasthan High Court", "rajasthan": "Rajasthan High Court",
    "p&h": "Punjab and Haryana High Court",
    "mp": "Madhya Pradesh High Court",
    "ori": "Orissa High Court", "orissa": "Orissa High Court",
    "gau": "Gauhati High Court",
    "hp": "Himachal Pradesh High Court",
    "utt": "Uttarakhand High Court",
}

# (kind, pattern). Order is irrelevant; overlaps are resolved by position/length.
_PATTERNS: List[Tuple[str, "re.Pattern[str]"]] = [
    ("SCC_ONLINE", re.compile(r"\b\d{4}\s+SCC\s+OnLine\s+[A-Za-z&]{2,6}\s+\d+")),
    ("SCC", re.compile(r"\(\d{4}\)\s*\d+\s*SCC(?:\s*\([A-Za-z]+\))?\s+\d+")),
    ("AIR", re.compile(r"\bAIR\s+\d{4}\s+[A-Za-z&]{2,6}(?:\s*\([A-Za-z]+\))?\s+\d+")),
    ("SCR", re.compile(r"[\[(]\d{4}[\])]\s*(?:Supp\.?\s*)?(?:\(?\d+\)?\s+)?SCR\s+\d+")),
    ("ILR", re.compile(r"\(\d{4}\)\s*(?:\d+\s+)?ILR\s+(?:\d+\s+)?[A-Za-z]+\s+\d+")),
    ("ILR", re.compile(r"\bILR\s*\(?\d{4}\)?\s*(?:\d+\s+)?[A-Za-z]+\.?\s+\d+")),
    ("NEUTRAL", re.compile(
        r"\b\d{4}\s*:\s*(?:INSC|DHC(?:-[A-Z]+)?)\s*:\s*\d+(?:-[A-Z]{1,3})?"
        r"|\b\d{4}\s+(?:INSC|DHC)\s+\d+")),
]

_TOK = r"(?:[A-Z][\w.&'’\-/]*|\([A-Za-z]{1,5}\)|of|and|&|for|by)"
_PARTY = rf"{_TOK}(?:\s+{_TOK}){{0,9}}"
_NAME_RE = re.compile(
    rf"(?P<p1>{_PARTY})\s+(?:v\.?|vs\.?|Vs\.?|versus)\s+(?P<p2>{_PARTY})$"
)
_LEAD_STOP = {"See", "Also", "Cf", "Cf.", "Vide", "In", "Per", "Compare", "Following", "And"}
_TRAIL_RE = re.compile(
    r"(?:,?\s*(?:reported\s+(?:in|at)|reported|cited\s+as|decided\s+in|at))$", re.I
)
_ABBREV = re.compile(
    r"\b(?:v|vs|no|nos|Ltd|No|Nos|Co|Corp|Pvt|Dr|Mr|Mrs|Ms|Smt|Shri|Sh|St|Inc|Anr|Ors|"
    r"Govt|Dept|Sec|Art|Ch|Vol|Supp|Addl|Jt|Hon|Rs|Cr|Cri|Mfg|para|paras|Ed)\."
)
_INITIAL = re.compile(r"\b[A-Z]\.")
_BOUNDARY = re.compile(r"[.;!?]\s+|\n\s*\n")
_SENT_END = re.compile(r"[.;!?](?=\s|$)|\n\s*\n")
_MAX_HOLDING = 600


def _collapse(s: str) -> str:
    return " ".join(s.split())


def _year(text: str) -> Optional[int]:
    m = re.search(r"\b(1[89]\d{2}|20\d{2})\b", text)
    return int(m.group(1)) if m else None


def _infer_court(kind: str, matched: str) -> Optional[str]:
    if kind in ("SCC", "SCR"):
        return SC_NAME
    if kind == "NEUTRAL":
        return "Delhi High Court" if "DHC" in matched else SC_NAME
    if kind == "SCC_ONLINE":
        code = matched.split()[-2]
        return _COURT_CODES.get(code.lower())
    if kind == "AIR":
        code = re.match(r"AIR\s+\d{4}\s+([A-Za-z&]{2,6})", matched).group(1)
        return _COURT_CODES.get(code.lower())
    if kind == "ILR":
        for word in re.findall(r"[A-Za-z]+", matched):
            if word.lower() in _COURT_CODES:
                return _COURT_CODES[word.lower()]
    return None


def is_reported_format(reporter: Optional[str]) -> bool:
    """True if `reporter` looks like a formal reporter / neutral citation."""
    if not reporter:
        return False
    return any(p.search(reporter) for _, p in _PATTERNS)


def _find_matches(text: str) -> List[Tuple[int, int, str]]:
    found = []
    for kind, pat in _PATTERNS:
        for m in pat.finditer(text):
            found.append((m.start(), m.end(), kind))
    found.sort(key=lambda t: (t[0], -(t[1] - t[0])))
    kept: List[Tuple[int, int, str]] = []
    for s, e, k in found:
        if kept and s < kept[-1][1]:
            continue
        kept.append((s, e, k))
    return kept


def _mask(text: str, spans: List[Tuple[int, int, str]]) -> str:
    """Same-length copy where non-sentence-ending periods become NUL."""
    chars = list(text)
    for m in _ABBREV.finditer(text):
        chars[m.end() - 1] = "\x00"
    for m in _INITIAL.finditer(text):
        chars[m.end() - 1] = "\x00"
    for s, e, _ in spans:
        for i in range(s, e):
            if chars[i] == ".":
                chars[i] = "\x00"
    return "".join(chars)


def _case_name(text: str, masked: str, start: int, lower: int) -> str:
    lo = max(lower, start - 250)
    bounds = list(_BOUNDARY.finditer(masked[lo:start]))
    if bounds:
        lo += bounds[-1].end()
    prefix = text[lo:start]
    prev = None
    while prev != prefix:
        prev = prefix
        prefix = re.sub(r"[\s,;:(\[\-–]+$", "", prefix)
        prefix = _TRAIL_RE.sub("", prefix)
    m = _NAME_RE.search(prefix)
    if not m:
        return ""
    p1 = m.group("p1").split()
    while p1 and p1[0] in _LEAD_STOP:
        p1.pop(0)
    if not p1:
        return ""
    return f"{' '.join(p1)} v. {' '.join(m.group('p2').split())}"


def _clean_holding(s: str) -> str:
    s = re.sub(r"\(\s*\)", "", s)
    s = re.sub(r"\s+([,.;:])", r"\1", s)
    s = re.sub(r"([,;:])\s*(?=[,;:])", "", s)
    return _collapse(s).strip(" ,;:")


def _holding(text: str, masked: str, cs: int, ce: int, name: str) -> str:
    bounds = [m.end() for m in _BOUNDARY.finditer(masked[:cs])]
    sstart = bounds[-1] if bounds else 0
    m = _SENT_END.search(masked, ce)
    send = m.end() if m else len(text)
    sentence = text[sstart:cs] + text[ce:send]
    cleaned = _clean_holding(sentence)
    content = cleaned.replace(name, "") if name else cleaned
    if len(content.strip(" ,.;:()")) < 40 and bounds:
        pstart = bounds[-2] if len(bounds) >= 2 else 0
        prev = _collapse(text[pstart:sstart])
        cleaned = f"{prev} {cleaned}".strip()
    if len(cleaned) > _MAX_HOLDING:
        cleaned = cleaned[:_MAX_HOLDING].rstrip()
    return cleaned


def extract_citations(text: str) -> List[RawCitation]:
    """Regex extraction of Indian citations in document order."""
    matches = _find_matches(text)
    masked = _mask(text, matches)
    out: List[RawCitation] = []
    prev_end = 0
    prev_name = ""
    for idx, (s, e, kind) in enumerate(matches, start=1):
        raw = _collapse(text[s:e])
        name = _case_name(text, masked, s, prev_end)
        gap = text[prev_end:s]
        if not name and out and re.fullmatch(r"[\s:;,/]*(?:and|also)?[\s:;,/]*", gap):
            name = prev_name  # parallel citation of the same case
        out.append(RawCitation(
            id=f"c{idx}",
            raw_text=raw,
            case_name=name,
            reporter=raw,
            year=_year(raw),
            court=_infer_court(kind, raw),
            claimed_holding=_holding(text, masked, s, e, name),
        ))
        prev_end, prev_name = e, name
    return out


class _GeminiCitation(BaseModel):
    raw_text: str
    case_name: str
    reporter: Optional[str] = None
    year: Optional[int] = None
    court: Optional[str] = None
    claimed_holding: str = ""


_PROMPT = (
    "Extract every legal case citation that literally appears in the text below. "
    "Do not add, infer or correct citations; raw_text must be copied verbatim from the text. "
    "For each give case_name, reporter (the citation string), year, court, and "
    "claimed_holding (the proposition the text attributes to the case).\n\nTEXT:\n"
)


def gemini_extract_citations(text: str, client=None, model: Optional[str] = None) -> List[RawCitation]:
    """LLM fallback for narrative citations.

    No API key -> []. Transient failures are retried in the background (3 attempts, 2 s / 4 s backoff);
    if Gemini keeps failing, APIUnavailable is raised so the UI can offer a retry.
    """
    client = client or get_client()
    if client is None:
        return []
    from google.genai import types as gtypes

    def call() -> List[_GeminiCitation]:
        resp = client.models.generate_content(
            model=model_name(model),
            contents=_PROMPT + text,
            config=gtypes.GenerateContentConfig(
                temperature=0.0,
                response_mime_type="application/json",
                response_schema=list[_GeminiCitation],
            ),
        )
        return [_GeminiCitation.model_validate(d) for d in json.loads(resp.text)]

    items = retry_call(call, "Gemini")
    haystack = _collapse(text)
    out: List[RawCitation] = []
    for it in items:
        if not it.raw_text or _collapse(it.raw_text) not in haystack:
            continue  # not literally in the document -> drop
        out.append(RawCitation(
            id=f"c{len(out) + 1}",
            raw_text=_collapse(it.raw_text),
            case_name=it.case_name,
            reporter=it.reporter or _collapse(it.raw_text),
            year=it.year,
            court=it.court,
            claimed_holding=it.claimed_holding,
        ))
    return out


def extract_citations_with_fallback(text: str, client=None) -> List[RawCitation]:
    found = extract_citations(text)
    if found:
        return found
    return gemini_extract_citations(text, client=client)
