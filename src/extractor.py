"""Citation extraction: regex-first, Gemini Flash structured-output fallback."""
import json
import re
from typing import List, Optional, Tuple

from pydantic import BaseModel, ValidationError

from src.llm import get_client, json_config, model_name, provider_name
from src.resilience import LLM_MAX_RETRY_AFTER_S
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
    ("ITR", re.compile(r"[\[(]\d{4}[\])]\s*\d+\s*ITR\s+\d+(?:\s*\([A-Za-z]+\))?")),
    ("CTR", re.compile(r"[\[(]\d{4}[\])]\s*\d+\s*CTR\s+\d+(?:\s*\([A-Za-z]+\))?")),
    ("TAXMAN", re.compile(r"[\[(]\d{4}[\])]\s*\d+\s*taxmann\.com\s*\d+(?:\s*\([A-Za-z]+\))?|\b\d+\s+Taxman\s+\d+", re.I)),
    ("DLT", re.compile(r"\b\d{4}\s*\(\d+\)\s*DLT\s+\d+|\(\d{4}\)\s*\d+\s*DLT\s+\d+")),
    ("COMPCAS", re.compile(r"[\[(]\d{4}[\])]\s*\d+\s*Comp\.?\s*Cas\.?\s+\d+(?:\s*\([A-Za-z]+\))?")),
    ("MANU", re.compile(r"\bMANU\s*/\s*[A-Z]{2,5}\s*/\s*\d{3,6}\s*/\s*\d{4}")),  # Manupatra vendor id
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
_LEAD_STOP = {"See", "Also", "Cf", "Cf.", "Vide", "In", "Per", "Compare", "Following", "And", "However", "Moreover",
              "Furthermore", "Thus", "Hence", "Finally", "Firstly", "Secondly", "Thirdly", "Similarly", "Accordingly",
              "Therefore", "Further", "Additionally", "Recently", "Subsequently", "Lastly", "Notably", "Indeed",
              "Reliance", "Relying", "Reference", "Refer", "As", "Per", "Under", "Even", "Again"}
_CONNECTORS = {"of", "and", "&", "for", "by"}  # lowercase glue words a party name never starts with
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
    if kind in ("ITR", "CTR", "TAXMAN", "COMPCAS", "DLT"):
        code = re.search(r"\(([A-Za-z]{2,6})\)\s*$", matched)
        if kind == "DLT":
            return "Delhi High Court"
        return _COURT_CODES.get(code.group(1).lower()) if code else None
    if kind == "MANU":
        code = re.split(r"\s*/\s*", matched)[1]
        return SC_NAME if code == "SC" else _COURT_CODES.get(code.lower())
    if kind == "AIR":
        code = re.match(r"AIR\s+\d{4}\s+([A-Za-z&]{2,6})", matched).group(1)
        return _COURT_CODES.get(code.lower())
    if kind == "ILR":
        for word in re.findall(r"[A-Za-z]+", matched):
            if word.lower() in _COURT_CODES:
                return _COURT_CODES[word.lower()]
    return None


VENDOR_RE = re.compile(r"SCC\s+OnLine|\bMANU\s*/|\bITR\b|\bCTR\b|taxmann|\bTaxman\b|\bDLT\b|Comp\.?\s*Cas", re.I)


def is_vendor_citation(citation: Optional[str]) -> bool:
    """True for commercial-vendor identifiers (SCC OnLine, Manupatra MANU/...), which open-access
    IndianKanoon rarely indexes verbatim."""
    return bool(citation and VENDOR_RE.search(citation))


def citation_year_value(citation: Optional[str]) -> Optional[int]:
    return _year(citation or "")


def structural_problem(citation: Optional[str], today_year: Optional[int] = None) -> Optional[str]:
    """Why a citation string is structurally impossible (not merely unfound), or None. Deliberately narrow:
    only facts we are sure of (future years, years before a reporter existed, zero volume or page)."""
    import datetime
    now = today_year or datetime.date.today().year
    for part in re.split(r"\s*/\s*", citation or ""):
        year = _year(part)
        if year and year > now:
            return f"the year {year} is in the future"
        if year and year < 1860:
            return f"the year {year} predates Indian law reports"
        if re.search(r"\bSCC\b(?!\s+OnLine)", part) and year and year < 1969:
            return "SCC began in 1969"
        if re.search(r"\bINSC\b", part) and year and year < 2023:
            return "Supreme Court neutral citations (INSC) began in 2023"
        nums = re.findall(r"(?<![\d:])\d+(?![\d:])", re.sub(r"[\[(]\d{4}[\])]|\b\d{4}\b", "", part))
        if nums and (int(nums[0]) == 0 or int(nums[-1]) == 0):
            return "volume or page 0 does not exist"
    return None


def extract_sections(text: str) -> List[str]:
    """Statutory sections mentioned in `text`, in order ('Section 263', 'Section 37(1)')."""
    seen: List[str] = []
    for m in re.finditer(r"\b(?:Sections?|Sec\.|S\.)\s*(\d+[A-Z]{0,2}(?:\(\d+\))?)", text or ""):
        label = f"Section {m.group(1)}"
        if label not in seen:
            seen.append(label)
    return seen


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
    while p1 and (p1[0] in _LEAD_STOP or p1[0] in _CONNECTORS):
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
    return [c for c, _, _ in extract_with_offsets(text)]


def extract_with_offsets(text: str) -> List[Tuple[RawCitation, int, int]]:
    """Like extract_citations, with each citation's (start, end) character span in `text`."""
    matches = _find_matches(text)
    masked = _mask(text, matches)
    out: List[Tuple[RawCitation, int, int]] = []
    prev_end = 0
    prev_name = ""
    for idx, (s, e, kind) in enumerate(matches, start=1):
        raw = _collapse(text[s:e])
        name = _case_name(text, masked, s, prev_end)
        gap = text[prev_end:s]
        if not name and out and re.fullmatch(r"[\s:;,/]*(?:and|also)?[\s:;,/]*", gap):
            name = prev_name  # parallel citation of the same case
        out.append((RawCitation(
            id=f"c{idx}",
            raw_text=raw,
            case_name=name,
            reporter=raw,
            year=_year(raw),
            court=_infer_court(kind, raw),
            claimed_holding=_holding(text, masked, s, e, name),
        ), s, e))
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

    def call() -> List[_GeminiCitation]:
        resp = client.models.generate_content(
            model=model_name(model, client),
            contents=_PROMPT + text,
            config=json_config(client, _GeminiCitation, as_list=True),
        )
        return [_GeminiCitation.model_validate(d) for d in json.loads(resp.text)]

    items = retry_call(call, provider_name(client), max_retry_after=LLM_MAX_RETRY_AFTER_S)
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


# ---------- noise: headings and defined terms that are not citations ----------

_NOISE_NAMES = {"morth", "arbitral tribunal", "conditions precedent", "the tribunal", "the court", "the authority",
                "the contract", "the agreement", "the claimant", "the respondent", "the petitioner", "concession agreement",
                "force majeure", "right of way", "appointed date", "independent engineer"}
_PARTY_PAIR = re.compile(r"\bv(?:s|\.|ersus)?\.?\s", re.I)


def scrub_noise(c: RawCitation) -> Optional[RawCitation]:
    """A genuine citation, or None. An entry needs a reporter citation or an 'X v. Y' pair of parties; a heading or
    defined term (MoRTH, Arbitral Tribunal, Conditions Precedent...) is never a case name."""
    name = (c.get("case_name") or "").strip()
    noisy = name.lower().strip(" .,:;") in _NOISE_NAMES
    if c.get("reporter"):
        return RawCitation(**{**c, "case_name": ""}) if noisy else c  # type: ignore[typeddict-item]
    if noisy or not _PARTY_PAIR.search(name + " "):
        return None
    return c


# ---------- one validator for case names: a sentence must never reach a search query ----------

_PAIR_RE = re.compile(rf"(?P<p1>{_PARTY})\s+(?:v\.?|vs\.?|Vs\.?|versus)\s+(?P<p2>{_PARTY})")
MAX_NAME_WORDS = 14


def party_pair(text: str) -> str:
    """The LAST 'X v. Y' pair in `text` ('Furthermore, in CIT v. Sunbeam Auto Ltd.' -> 'CIT v. Sunbeam Auto Ltd.'),
    with lead-in words dropped; '' if there is none."""
    best = None
    for m in _PAIR_RE.finditer(text):
        best = m
    if best is None:
        return ""
    p1 = text[best.start("p1"): best.end("p1")].split()
    while p1 and (p1[0] in _LEAD_STOP or p1[0] in _CONNECTORS):
        p1.pop(0)
    p2 = text[best.start("p2"): best.end("p2")].split()
    return f"{' '.join(p1)} v. {' '.join(p2)}" if p1 and p2 else ""


def sanitize_case_name(name: Optional[str]) -> str:
    """A clean case name, or ''. Already-clean names pass through unchanged; a sentence, a lead-in or a paragraph is
    cut down to its last 'X v. Y' pair; anything else that is not a short name is dropped (never sent to a search)."""
    name = _collapse(name or "")
    if not name:
        return ""
    first = name.split()[0]
    has_boundary = bool(_BOUNDARY.search(_mask(name, [])))
    if len(name.split()) <= MAX_NAME_WORDS and not has_boundary and first not in _LEAD_STOP and not re.match(r"^\d+\s*[.)]", name):
        return name
    pair = party_pair(name)
    if pair:
        return pair
    return name if len(name.split()) <= 8 and not has_boundary and first not in _LEAD_STOP else ""
