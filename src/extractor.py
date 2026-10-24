"""Citation extraction: regex-first, Gemini Flash structured-output fallback."""
import json
import re
from typing import List, Optional, Tuple

from pydantic import BaseModel, ValidationError

from src.llm import get_client, json_config, model_name, provider_name
from src.resilience import LLM_MAX_RETRY_AFTER_S
from src.resilience import retry_call
from src.textfmt import DATE_PATTERN, clip_sentence, parse_date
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
    ("DLT", re.compile(r"\b\d{4}\s*\(\d+\)\s*DLT\s*\d+|\(\d{4}\)\s*\d+\s*DLT\s*\d+|\b\d{1,3}\s*\(\d{4}\)\s*DLT\s*\d+")),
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

# Unreported court and tribunal case numbers (2026-10-24). Next to a reporter citation they are that citation's metadata; after a party pair
# ('X v. Y, W.P.(C) No. 4567/2019') they are a citation of their own; anywhere else (the brief's own heading) they are nothing.
_DOCKET = re.compile(
    r"\b(?:I\.?T\.?A\.?|Income\s+Tax\s+Appeal|Tax\s+Appeal|W\.?\s*P\.?\s*\((?:C|Crl\.?|Civil)\)|Writ\s+Petition(?:\s*\((?:C|Civil|Crl\.?)\))?|W\.?P\.?"
    r"|S\.?L\.?P\.?\s*\((?:C|Civil|Crl\.?|Criminal)\)|S\.?L\.?P\.?|C\.?A\.?|Civil\s+Appeal|Crl\.?\s*A\.?|Criminal\s+Appeal"
    r"|O\.?M\.?P\.?(?:\s*\((?:COMM|I|T)\))?|F\.?A\.?O\.?|R\.?F\.?A\.?|L\.?P\.?A\.?|C\.?S\.?\s*\((?:OS|COMM)\)|C\.?W\.?P\.?|ARB\.?\s*P\.?)"
    r"\s*(?:\(\s*[A-Za-z]{1,6}\s*\)\s*)?(?:No\.?s?\.?\s*)?\d{1,6}(?:\s*/\s*[A-Za-z]{2,6})?\s*(?:/|\s+of\s+)\s*(?:19|20)\d{2}\b", re.I)
_ADJACENT = re.compile(r"[\s:;,/()\[\]]*(?:and|also|in)?[\s:;,/()\[\]]*")
_DECIDED = re.compile(r"[\s,;(]*(?:dated|decided\s+on|judgment\s+dated|order\s+dated|pronounced\s+on|delivered\s+on)\s+(" + DATE_PATTERN + r")\)?",
                      re.I)

_TOK = r"(?:[A-Z][\w.&'’\-/]*|\([A-Za-z]{1,5}\)|of|and|&|for|by)"
# A comma belongs INSIDE an official party's name when an office or institution is followed by its place ('Additional District Magistrate,
# Jabalpur'; 'Commissioner of Income Tax, Delhi'; root-cause pass 2026-10-25, CS-B15). 'Court' and 'Tribunal' are left out: 'Before the
# Tribunal, Foo v. Bar' is a lead-in, not a party.
_OFFICE = (r"(?:Magistrate|Collector|Commissioner|Officer|Registrar|Tahsildar|Mamlatdar|Secretary|Director|Superintendent|Inspector|Controller|"
           r"Corporation|Municipality|Bank|Council|Board|Authority|Committee|Panchayat|Trust|Society|Tax|Taxes|Customs|Excise|Police)")
_TOKC = rf"(?:{_OFFICE},(?=\s+[A-Z])|{_TOK})"
_PARTY = rf"{_TOKC}(?:\s+{_TOKC}){{0,9}}"
_NAME_RE = re.compile(
    rf"(?P<p1>{_PARTY})\s+(?:v\.?|vs\.?|Vs\.?|versus)\s+(?P<p2>{_PARTY})$"
)
_LEAD_STOP = {"See", "Also", "Cf", "Cf.", "Vide", "In", "Per", "Compare", "Following", "And", "However", "Moreover",
              "Furthermore", "Thus", "Hence", "Finally", "Firstly", "Secondly", "Thirdly", "Similarly", "Accordingly",
              "Therefore", "Further", "Additionally", "Recently", "Subsequently", "Lastly", "Notably", "Indeed",
              "Reliance", "Relying", "Reference", "Refer", "As", "Per", "Under", "Even", "Again"}
TABLE_HEADERS = {"principle", "sr", "sno", "case", "date", "particulars", "citation", "proposition", "ratio"}   # column headings of an authorities table, never part of a party name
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
    for kind, pat in _PATTERNS + [("DOCKET", _DOCKET)]:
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
    if "|" in prefix:   # a table cell never continues into the next one
        prefix = prefix.rsplit("|", 1)[1]
    prev = None
    while prev != prefix:
        prev = prefix
        prefix = re.sub(r"[\s,;:(\[\-–]+$", "", prefix)
        prefix = _TRAIL_RE.sub("", prefix)
    m = _NAME_RE.search(prefix)
    if not m:
        return ""
    p1 = m.group("p1").split()
    while p1 and (p1[0] in _LEAD_STOP or p1[0] in _CONNECTORS or (len(p1) > 1 and p1[0].lower().strip(".:") in TABLE_HEADERS)):
        p1.pop(0)
    if not p1:
        return ""
    return f"{' '.join(p1)} v. {' '.join(m.group('p2').split())}"


def _clean_holding(s: str) -> str:
    s = re.sub(r"\(\s*\)", "", s)
    s = re.sub(r"\s+([,.;:])", r"\1", s)
    s = re.sub(r"([,;:])\s*(?=[,;:])", "", s)
    return _collapse(s).strip(" ,;:")


_MAX_HOLDING = 900
_LIST_MARK = re.compile(r"^[ \t]*(?:\(?\d{1,3}[.)]|\([a-zA-Z]{1,4}\)|[ivxIVX]{1,5}[.)]|[a-zA-Z][.)]|[\u2022\u25aa\u25e6\u25cf*\-\u2013\u2014])[ \t]+")
_LEAD_SEP = re.compile(r"^[\s,;:\-\u2013\u2014|]+")
_STRONG_BOUNDARY = re.compile(r"[.!?]\s+|\n\s*\n")
_STRONG_END = re.compile(r"[.!?](?=\s|$)|\n\s*\n")
MIN_CONTENT_WORDS = 4
_GLUE = {"the", "and", "for", "see", "also", "dated", "vide", "cf", "per", "ibid", "supra", "infra", "para", "paras", "paragraph"}


_BOILERPLATE = re.compile(   # lead-ins that introduce a list of authorities but assert nothing about any of them
    r"\b(?:this|the)\s+(?:position|principle|proposition|view|submission)\s+is\s+(?:supported|borne\s+out|fortified|reinforced)\s+by\b"
    r"|\bthe\s+following\s+(?:authorities|decisions|judgments|precedents|cases)\b"
    r"|\bsee\s+(?:also\s+)?(?:the\s+)?(?:consolidated\s+)?table\b[^:)]*|\bfull\s+case-?law\s+analysis\b|\bat\s+part\s+[ivx]+\s+below\b", re.I)


def content_words(claim: str, name: str = "", reporter: str = "") -> List[str]:
    """The words of a claim that are NOT a case title or citation: party pairs, citations, brackets, years and lead-ins removed.
    A claim left with fewer than MIN_CONTENT_WORDS of them asserts nothing: it is only a title."""
    t = claim or ""
    for piece in (name, reporter):
        if piece:
            t = t.replace(piece, " ")
    for st, en, _ in reversed(_find_matches(t)):
        t = t[:st] + " " + t[en:]
    t = _PAIR_RE.sub(" ", t)
    t = _BOILERPLATE.sub(" ", t)
    t = re.sub(r"\([^)]*\)|\[[^\]]*\]", " ", t)
    t = re.sub(r"[\d.,;:/()\-\u2013\u2014|]+", " ", t)
    return [w for w in t.split() if len(w) > 2 and w.lower() not in _GLUE]


def _holding(text: str, masked: str, cs: int, ce: int, name: str, spans: Optional[List[Tuple[int, int, str]]] = None) -> str:
    spans = spans or []
    # 1. a numbered / lettered / bulleted item (or a table row): the proposition is the WHOLE item, never cut at a dash, colon or semicolon
    ls = text.rfind("\n", 0, cs) + 1
    le = text.find("\n", ce)
    le = len(text) if le < 0 else le
    line = text[ls:le]
    mark = _LIST_MARK.match(line)
    one_citation = sum(1 for st, _, _ in spans if ls <= st < le) <= 1   # an item citing several authorities is split by ';' like prose
    if (mark or "|" in line) and one_citation:
        body_start = ls + (mark.end() if mark else 0)
        before = _collapse(text[body_start:cs]).strip(" ,;:|-\u2013\u2014")
        after = _LEAD_SEP.sub("", text[ce:le])
        heading = len(before.split()) <= 20 and not _BOUNDARY.search(masked[body_start:cs].strip())
        if "|" in line:   # a table row: the assertion is in the cells that are not just a title/citation
            cells = [c for c in (x.strip() for x in line.split("|")) if c]
            keep = [c for c in cells if len(content_words(c, name)) >= MIN_CONTENT_WORDS]
            claim = _clean_holding(" ".join(keep)) if keep else ""
        else:
            claim = _clean_holding(after if heading else text[body_start:le])
        if len(claim) >= 12:
            return clip_sentence(claim, _MAX_HOLDING)
    # 2. the sentence around the citation
    bounds = [m.end() for m in _BOUNDARY.finditer(masked[:cs])]
    sstart = bounds[-1] if bounds else 0
    m = _SENT_END.search(masked, ce)
    send = m.end() if m else len(text)
    cleaned = _clean_holding(text[sstart:cs] + text[ce:send])
    if len(content_words(cleaned, name)) < MIN_CONTENT_WORDS:
        # a title-only claim: the citation is one of a ';'-separated run (A, cite; B, cite; and C, cite), so take the whole
        # sentence of the run (strong boundaries only), lead-in and trailing assertion included
        sb = [m2.end() for m2 in _STRONG_BOUNDARY.finditer(masked[:cs])]
        ss = sb[-1] if sb else 0
        lead = text[ss:cs]
        for st, en, _ in sorted([sp for sp in spans if ss <= sp[0] < cs], reverse=True):   # the other authorities of the run are not this one's claim
            lead = lead[:st - ss] + " " + lead[en - ss:]
        lead = _clean_holding(_PAIR_RE.sub(" ", lead))
        if len(content_words(lead, name)) >= MIN_CONTENT_WORDS:
            cleaned = lead
    content = cleaned.replace(name, "") if name else cleaned
    if len(content.strip(" ,.;:()")) < 40 and bounds:
        pstart = bounds[-2] if len(bounds) >= 2 else 0
        if not any(pstart <= st < sstart for st, _, _ in spans):   # never borrow a sentence that holds another citation
            cleaned = f"{_collapse(text[pstart:sstart])} {cleaned}".strip()
    return clip_sentence(_tidy_claim(cleaned, name), _MAX_HOLDING)   # whole sentences, never cut mid-word


# the proposition, not the sentence furniture around the citation (live QA, 2026-10-21: '...; but where no loss at all is caused, nothing is
# payable, as held in Kailash Nath ...' became the claim 'but where no loss at all is caused, nothing is payable, as held in.')
_ATTRIBUTION_TAIL = re.compile(r"[\s,;:]*(?:\bas\s+)?\b(?:held|laid\s+down|observed|explained|reiterated|recogni[sz]ed|followed)\s+(?:by|in)"
                               r"(?:\s+the\s+Hon(?:'|’)?ble\s+[A-Z][A-Za-z ]{0,30}?)?[\s,;:.]*$", re.I)
_LEAD_CONNECTIVE = re.compile(r"^(?:but|and|however|further|moreover|while|whereas)\b[,]?\s+", re.I)


def _tidy_claim(claim: str, name: str) -> str:
    out = claim or ""
    if name:
        out = out.replace(name, " ")
    out = _collapse(out).strip(" ,;:.")
    out = _ATTRIBUTION_TAIL.sub("", out).strip(" ,;:.")
    m = _LIST_MARK.match(out)
    if m and len(out) - m.end() >= 12:
        out = out[m.end():]
    out = _LEAD_CONNECTIVE.sub("", out)
    return out if len(content_words(out, name)) >= MIN_CONTENT_WORDS else (claim or "")


def extract_citations(text: str) -> List[RawCitation]:
    """Regex extraction of Indian citations in document order."""
    return [c for c, _, _ in extract_with_offsets(text)]


def extract_with_offsets(text: str) -> List[Tuple[RawCitation, int, int]]:
    """Like extract_citations, with each citation's (start, end) character span in `text` (a merged docket included in the span)."""
    matches = _find_matches(text)
    masked = _mask(text, matches)
    items: List[dict] = []
    prev_end = 0
    prev_name = ""
    for s, e, kind in matches:
        name = _case_name(text, masked, s, prev_end)
        gap = text[prev_end:s]
        if not name and items and re.fullmatch(r"[\s:;,/]*(?:and|also)?[\s:;,/]*", gap):
            name = prev_name  # parallel citation of the same case
        items.append({"s": s, "e": e, "kind": kind, "raw": _collapse(text[s:e]), "name": name})
        prev_end, prev_name = e, name
    merged: List[dict] = []
    for it in items:   # a docket beside a reporter citation of the same case is its metadata, never a second authority
        prev = merged[-1] if merged else None
        beside = prev is not None and _ADJACENT.fullmatch(text[prev["e"]:it["s"]]) is not None
        if it["kind"] == "DOCKET" and beside and prev["kind"] != "DOCKET" and not prev.get("docket"):
            prev.update(docket=it["raw"], e=it["e"])
            continue
        if it["kind"] != "DOCKET" and beside and prev["kind"] == "DOCKET":
            merged[-1] = {**it, "docket": prev["raw"], "s": prev["s"], "name": it["name"] or prev["name"]}
            continue
        merged.append(it)
    final = [it for it in merged if it["kind"] != "DOCKET" or it["name"]]   # a bare case number (the brief's own heading) is not a citation
    spans = [(it["s"], it["e"], it["kind"]) for it in final]
    out: List[Tuple[RawCitation, int, int]] = []
    for idx, it in enumerate(final, start=1):
        s, e = it["s"], it["e"]
        dm = _DECIDED.match(text, e)
        decided = parse_date(dm.group(1)) if dm else None
        claim = _holding(text, masked, s, e, it["name"], spans)
        for piece in filter(None, (it.get("docket"), _collapse(dm.group(0)).strip(" ,;()") if dm else None)):
            claim = _clean_holding(claim.replace(piece, " "))   # metadata, not the proposition
        docket_only = it["kind"] == "DOCKET"
        rc = RawCitation(
            id=f"c{idx}",
            raw_text=it["raw"],
            case_name=it["name"],
            reporter=None if docket_only else it["raw"],
            year=(decided.year if decided else None) if docket_only else _year(it["raw"]),   # a docket's year is when it was filed
            court=None if docket_only else _infer_court(it["kind"], it["raw"]),
            claimed_holding=claim,
        )
        if it.get("docket") or docket_only:
            rc["docket"] = it["raw"] if docket_only else it["docket"]
        if decided:
            rc["decided_on"] = decided.isoformat()
        out.append((rc, s, e))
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
            claimed_holding=_tidy_claim(it.claimed_holding or "", it.case_name or ""),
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
    words = name.split()
    while len(words) > 2 and words[0].lower().strip(".:|") in TABLE_HEADERS:   # 'Principle Larsen & Toubro ...'
        words.pop(0)
    name = " ".join(words)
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
