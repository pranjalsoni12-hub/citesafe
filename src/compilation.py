"""Hierarchy-aware parsing of a legal compilation / brief.

PRIMARY authority = a row of the Table of Authorities (serial no. + case title + citation [+ date, proposition]).
SECONDARY citation = a citation found INSIDE a primary's body text (an excerpt, a quoted finding). Secondary
citations are recorded with provenance (parent, page, context, role) and are never verified, scored, charged,
or called Fabricated.

Everything here is deterministic (layout-aware regexes), so the same file always parses the same way. If no
Table of Authorities is recognised the parse is "flat": every citation is primary (the previous behaviour).
"""
import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

from src.context import context_name
from src.textfmt import clip_sentence
from src.documents import Document, pages_from_text
from src.doctype import pleading_markers
from src.extractor import (_BOUNDARY, content_words, _SENT_END, _find_matches, _mask, extract_with_offsets, gemini_extract_citations,
                           scrub_noise, sanitize_case_name, _PARTY)
from src.entities import cluster_indices, same_entity
from src.retriever import split_parties
from src.types import RawCitation

STATUS_OK = "INTERNAL_REFERENCE_OK"
ROLE_APPROVAL, ROLE_DISTINGUISHED = "Cited with approval", "Distinguished"
ROLE_OVERRULED, ROLE_REFERRED = "Overruled / doubted", "Referred to by the Bench"

_STARTS_WITH_PARTIES = re.compile(rf"^{_PARTY}\s+(?:v\.?|vs\.?|versus)\s+")
_V = re.compile(r"\s(?:v\.?|vs\.?|versus)\s", re.I)
_SERIAL = re.compile(r"^(\d{1,3})\s*[.):\-]?\s*(?:\|\s*)?(\S.*)$")
_HEADER = re.compile(r"(?i)\b(s(?:r|erial)?\.?\s*no\.?|case\s*(?:title|name)|citation|decided\s*on|"
                     r"date\s*of\s*(?:judgment|decision)|relevant|propos|para)")
_NOISE = re.compile(r"(?i)^(?:-?\s*page\s*\d+(?:\s*of\s*\d+)?\s*-?|-\s*\d+\s*-|\d+)$")
_MONTHS = r"Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|Jul(?:y)?|Aug(?:ust)?|Sep(?:t(?:ember)?)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?"
_DATE = re.compile(rf"\b\d{{1,2}}[./-]\d{{1,2}}[./-](?:\d{{4}}|\d{{2}})\b|\b\d{{1,2}}(?:st|nd|rd|th)?\s+(?:{_MONTHS})\.?,?\s+\d{{4}}\b",
                   re.I)
_PAGES = re.compile(r"(?i)\b(?:pp?\.?|pages?|paras?\.?|paragraphs?)\s*[\d,\s\-–and]+")
_COURT = re.compile(r"(?i)\b(Supreme Court of India|Supreme Court|[A-Z][A-Za-z]+(?: [A-Z][A-Za-z]+)? High Court"
                    r"(?:\s*\((?:Division|Single|Full) Bench\))?|NCLAT|NCLT|ITAT|Division Bench)")
_STOP_KEYS = {"union", "state", "india", "limited", "ltd", "company", "authority", "others", "anr", "ors", "the",
              "and", "of", "for", "pvt", "private", "corporation", "commissioner", "government", "govt"}

_APPROVAL = ("approv", "affirm", "followed", "relied", "reaffirm", "endorse", "upheld", "applied")
_DISTINGUISH = ("distinguish", "not applicable", "inapplicable", "does not apply", "different from")
_OVERRULE = ("overrul", "no longer good law", "doubted", "disapprov", "dissent")
_PARALLEL_GAP = re.compile(r"[\s:;,/]*(?:and|also|alias)?[\s:;,/]*")


@dataclass
class Parsed:
    hierarchy: str  # "toa" | "flat"
    citations: List[RawCitation]  # the PRIMARY authorities to verify
    authorities: Dict[str, Any]  # the exact JSON schema served by /authorities
    notes: List[str] = field(default_factory=list)
    meta: Dict[str, Dict[str, Any]] = field(default_factory=dict)  # per citation id: provenance for the analysis JSON
    raw_mentions: int = 0  # distinct raw citation strings found before clustering (entities = len(citations))


def _alnum(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", (s or "").lower())


def _collapse(s: str) -> str:
    return " ".join((s or "").split())


def _key(side: str) -> str:
    toks = re.findall(r"[A-Za-z]{3,}", side)
    for t in toks:
        if len(t) >= 4 and t.lower() not in _STOP_KEYS:
            return t.lower()
    return toks[0].lower() if toks else ""


def _title_keys(title: str) -> Tuple[str, str]:
    parts = _V.split(" " + title + " ", maxsplit=1)
    return (_key(parts[0]), _key(parts[1])) if len(parts) == 2 else (_key(title), "")


# ---------- Table of Authorities rows ----------

@dataclass
class _Row:
    serial: int
    cells: List[List[str]]  # per column, the text fragments of every physical line of the row (column-bound)
    pages: List[int]
    roles: List[str]


_ROLE_PATTERNS = [("serial", r"s(?:r|erial)?\.?\s*no|^no\.?$|^#$"), ("title", r"case|title|name|authority|judgment"),
                  ("citation", r"citation|reporter|cited"), ("date", r"decided|date"),
                  ("proposition", r"propos|relevan|issue|held|summary|ratio|principle"), ("paras", r"para|page")]


def _norm_line(raw: str) -> str:
    return re.sub(r"\s{2,}", " | ", raw.strip())


def _is_noise(line: str) -> bool:
    return not line or bool(_NOISE.match(line))


def _header_cells(raw: str) -> List[Tuple[int, str]]:
    return [(m.start(), m.group(0)) for m in re.finditer(r"\S+(?:\s\S+)*", raw)]


def _header_columns(raw: str) -> Optional[Tuple[List[int], List[str]]]:
    """If `raw` is the table's header row, return (column start offsets, column roles)."""
    cells = _header_cells(raw)
    if len(cells) < 3 or len(_HEADER.findall(raw)) < 2:
        return None
    roles = []
    for _, text in cells:
        role = next((r for r, pat in _ROLE_PATTERNS if re.search(pat, text.lower())), "other")
        roles.append(role)
    if "title" not in roles:
        return None
    starts = [0] + [max(0, st - 2) for st, _ in cells[1:]]
    return starts, roles


def _slice(raw: str, starts: List[int]) -> List[str]:
    bounds = starts + [max(len(raw), starts[-1]) + 1]
    return [raw[bounds[i]:bounds[i + 1]].strip() for i in range(len(starts))]


def _find_rows(doc: Document) -> Tuple[List[_Row], List[int]]:
    rows: List[_Row] = []
    toa_pages: List[int] = []
    current: Optional[_Row] = None
    last_serial = 0
    columns: Optional[Tuple[List[int], List[str]]] = None
    done = False
    heading_seen = False  # a real Table of Authorities announces itself; numbered paragraphs do not
    pleading = bool(pleading_markers(doc.text))

    def touch(row: _Row, number: int) -> None:
        if number not in row.pages:
            row.pages.append(number)
        if number not in toa_pages:
            toa_pages.append(number)

    for page in doc.pages:
        if done:
            break
        for raw in (page.layout or page.text).splitlines():
            if _is_noise(raw.strip()):
                continue
            header = _header_columns(raw)
            if header:
                columns = header
                continue
            if re.match(r"(?i)^\s*(table of authorities|list of authorities|index|compilation)\b", raw):
                heading_seen = True
                continue
            if columns:  # column-bound parsing: serial in column 0, every other cell stays in its own column
                starts, roles = columns
                cells = _slice(raw, starts)
                ci = roles.index("serial") if "serial" in roles else 0
                m = re.fullmatch(r"(\d{1,3})\s*[.)]?", cells[ci])
                if m:
                    serial = int(m.group(1))
                    expected = serial <= 3 if not rows else serial == last_serial + 1
                    if expected:
                        current = _Row(serial, [[c] if c else [] for c in cells], [page.number], roles)
                        rows.append(current)
                        last_serial = serial
                        touch(current, page.number)
                        continue
                if current is not None and raw[:1].isspace() and any(cells):
                    for k, c in enumerate(cells):
                        if c:
                            current.cells[k].append(c)
                    touch(current, page.number)
                    continue
                if current is not None:
                    done = True  # text starting at the left margin that is not a row: the table has ended
                    break
            else:  # no header seen: rows must be single lines "N  Title v. Title  citation  date ..."
                line = _norm_line(raw)
                m = _SERIAL.match(line)
                if m:
                    serial = int(m.group(1))
                    expected = serial <= 3 if not rows else serial == last_serial + 1
                    # a numbered PARAGRAPH is not a row: without a heading a row must be short with the parties up front,
                    # and a pleading (petition, written submissions...) never gets rows inferred from its numbering
                    row_like = heading_seen or (not pleading and len(line) <= 140 and bool(_STARTS_WITH_PARTIES.match(m.group(2))))
                    if expected and row_like and _V.search(" " + m.group(2) + " "):
                        current = _Row(serial, [[m.group(2)]], [page.number], ["title"])
                        rows.append(current)
                        last_serial = serial
                        touch(current, page.number)
                        continue
                if current is not None and raw[:1].isspace() and len(line) <= 120:
                    current.cells[0].append(line)
                    touch(current, page.number)
                    continue
                if current is not None:
                    done = True
                    break
    return rows, toa_pages


def _clean_title(s: str) -> str:
    s = re.sub(r"\s*\|\s*", " ", s)
    s = re.sub(r"(?i)\b(?:citation|decided on|date)\b:?", " ", s)
    return _collapse(s).strip(" ,;:-–|")


def _row_fields(row: _Row) -> Optional[Dict[str, Any]]:
    by_role: Dict[str, str] = {}
    for role, frags in zip(row.roles, row.cells):
        text = _collapse(" ".join(frags))
        by_role[role] = (by_role.get(role, "") + " " + text).strip() if role in by_role else text
    if len(row.cells) > 1 or "title" in by_role:
        title_cell = by_role.get("title", "")
        cite_cell = by_role.get("citation", "")
        flat = _collapse(" ".join([title_cell, cite_cell, by_role.get("date", "")]))
        date_text = by_role.get("date", "")
        prop = by_role.get("proposition", "")
        triples = extract_with_offsets(_collapse(" ".join([cite_cell, title_cell]))) if cite_cell else []
        if not triples:  # citation may sit in the title cell on grids without a citation column
            triples = extract_with_offsets(flat)
        title_src = title_cell
        if triples and not cite_cell:
            title_src = flat[:min(s for _, s, _ in triples)]
        title = _clean_title(title_src)
        date_m = _DATE.search(date_text) or _DATE.search(flat)
        raw_for_court = flat + " " + prop
    else:  # single-line fallback (no header): everything is in one cell
        flat = _collapse(" ".join(row.cells[0]).replace("|", " "))
        triples = extract_with_offsets(flat)
        date_m = _DATE.search(flat)
        first = min([s for _, s, _ in triples] + ([date_m.start()] if date_m else []) + [len(flat)])
        title = _clean_title(flat[:first])
        tail_start = max([e for _, _, e in triples] + ([date_m.end()] if date_m else []) + [first])
        prop = _PAGES.sub(" ", flat[tail_start:])
        prop = _collapse(re.sub(r"^[\s|,;:\-–]+", "", prop))
        raw_for_court = flat
    sides = _V.split(" " + title + " ", maxsplit=1)
    if len(sides) != 2 or not re.search(r"[A-Za-z]{3,}", sides[0]) or not re.search(r"[A-Za-z]{3,}", sides[1]):
        return None
    cites: List[str] = []
    for c, _, _ in triples:
        if c["raw_text"] not in cites:
            cites.append(c["raw_text"])
    court_m = _COURT.search(raw_for_court)
    court = court_m.group(1) if court_m else (triples[0][0]["court"] if triples else None)
    if court and court.lower() == "division bench" and triples and triples[0][0]["court"]:
        court = f"{triples[0][0]['court']} (Division Bench)"
    date = date_m.group(0) if date_m else None
    year = None
    if date:
        ym = re.search(r"\b(\d{4})\b", date)
        year = int(ym.group(1)) if ym else None
    year = year or (triples[0][0]["year"] if triples else None)
    prop = _PAGES.sub(" ", prop)
    raw = _collapse(" ".join(" ".join(frags) for frags in row.cells).replace("|", " "))
    return {"serial": row.serial, "raw": raw, "title": title, "citation": " / ".join(cites) if cites else None,
            "citations": cites, "date": date, "court": court, "year": year,
            "proposition": _collapse(prop) if len(_collapse(prop)) >= 12 else "", "toa_pages": row.pages}


# ---------- body: anchors, segments, secondary citations ----------

def _serial_label(serial: int) -> "re.Pattern[str]":
    return re.compile(rf"(?i)\b(?:s(?:r|erial)?\.?\s*no\.?|tab|item|annexure|case)\s*[-:.]?\s*0*{serial}\b")


def _is_heading_like(line: str) -> bool:
    return len(line) <= 170 and not re.search(r"[.;:]\s*$", line.strip())


def _role(window: str) -> str:
    w = window.lower()
    if any(c in w for c in _OVERRULE):
        return ROLE_OVERRULED
    if any(c in w for c in _DISTINGUISH):
        return ROLE_DISTINGUISHED
    if any(c in w for c in _APPROVAL):
        return ROLE_APPROVAL
    return ROLE_REFERRED


def _sentence(text: str, masked: str, s: int, e: int) -> str:
    """The sentence a citation sits in (abbreviation periods like 'v.' and 'Ltd.' do not end it)."""
    bounds = [m.end() for m in _BOUNDARY.finditer(masked[:s])]
    start = bounds[-1] if bounds else 0
    m = _SENT_END.search(masked, e)
    return text[start: m.end() if m else len(text)]


def _merge_parallel(triples: List[Tuple[RawCitation, int, int]], text: str) -> List[Tuple[RawCitation, int, int]]:
    merged: List[Tuple[RawCitation, int, int]] = []
    for c, s, e in triples:
        if merged:
            pc, ps, pe = merged[-1]
            if _PARALLEL_GAP.fullmatch(text[pe:s]) and (not c["case_name"] or c["case_name"] == pc["case_name"]):
                combined = dict(pc)
                combined["raw_text"] = f"{pc['raw_text']} / {c['raw_text']}"
                combined["reporter"] = combined["raw_text"]
                merged[-1] = (RawCitation(**combined), ps, e)  # type: ignore[typeddict-item]
                continue
        merged.append((c, s, e))
    return merged


_PARA_NO = re.compile(r"^\s*[\(\[]?(\d{1,3})\s*[.)\]]")
_NUMBERED_LINE = re.compile(r"(?m)^[ \t]*(\d{1,3})\.[ \t]+(?=\S)")
_BLANK = re.compile(r"\n[ \t]*\n+")


def _location(text: str, spans: List[Tuple[int, int, int]], offset: int, numbered: bool = False) -> Dict[str, Optional[int]]:
    """Where in a document an offset sits: Page (None for a single page), Para = the nth blank-line-separated paragraph on
    that page (None when the page is one block), Line = the line within that paragraph (within the page when it has no
    paragraphs). `numbered=True` (court orders) prefers the paragraph number the order itself prints ('12.')."""
    page = _page_of(offset, spans)
    start = next((s_ for n, s_, _ in spans if n == page), 0)
    end = next((e_ for n, _, e_ in spans if n == page), len(text))
    page_text = text[start:end]
    rel = max(0, min(offset - start, len(page_text)))
    seps = list(_BLANK.finditer(page_text))
    seps = [m for i, m in enumerate(seps) if page_text[(seps[i - 1].end() if i else 0):m.start()].strip()]  # ignore leading blanks
    before = [m for m in seps if m.end() <= rel]
    para_start = before[-1].end() if before else 0
    para = len(before) + 1 if seps else None
    base = para_start if seps else 0
    if numbered:   # a court order prints its own paragraph numbers ("15. In the case of..."): the last one before the citation
        marks = list(_NUMBERED_LINE.finditer(page_text[:rel]))
        if marks:
            para, base = int(marks[-1].group(1)), marks[-1].start()
    line = page_text[base:rel].count("\n") + 1
    return {"page": page if len(spans) > 1 else None, "para": para, "line": line}


def numbered_source(pages: List[Tuple[int, str]]) -> List[Dict[str, Any]]:
    """A document as the audit numbers it: [{page, paragraphs: [{para, lines}]}]. The SAME rule as `_location`: Page is None for a single page,
    Para is the nth blank-line-separated paragraph on the page (None when the page is one block), Line is the line inside that paragraph (inside
    the page when it has no paragraphs). 'Mentioned in brief: Page 4, Para 2, Line 7' therefore points at exactly one line here."""
    out: List[Dict[str, Any]] = []
    for number, page_text in pages:
        seps = list(_BLANK.finditer(page_text))
        seps = [m for i, m in enumerate(seps) if page_text[(seps[i - 1].end() if i else 0):m.start()].strip()]
        if not seps:
            blocks: List[Tuple[Optional[int], str]] = [(None, page_text)]
        else:
            starts = [0] + [m.end() for m in seps]
            ends = [m.start() for m in seps] + [len(page_text)]
            blocks = [(i + 1, page_text[a:b]) for i, (a, b) in enumerate(zip(starts, ends))]
        out.append({"page": number if len(pages) > 1 else None,
                    "paragraphs": [{"para": n, "lines": [ln.rstrip("\r") for ln in body.split("\n")]} for n, body in blocks]})
    return out


def location_body(loc: Optional[Dict[str, Optional[int]]]) -> Optional[str]:
    """'Page 4, Para 2, Line 7' (parts that are unknown are left out)."""
    if not loc:
        return None
    parts = [f"{label} {loc[key]}" for key, label in (("page", "Page"), ("para", "Para"), ("line", "Line")) if loc.get(key)]
    return ", ".join(parts) or None


def format_location(loc: Optional[Dict[str, Optional[int]]]) -> Optional[str]:
    """'Mentioned in brief: Page 4, Para 2, Line 7': the place in the advocate's own draft, never in the judgment."""
    body = location_body(loc)
    return f"Mentioned in brief: {body}" if body else None


def format_locations(locs: Optional[List[Dict[str, Optional[int]]]]) -> List[str]:
    """Every distinct occurrence, in document order, as 'Mentioned in brief: ...' strings."""
    out: List[str] = []
    for loc in locs or []:
        f = format_location(loc)
        if f and f not in out:
            out.append(f)
    return out


def _page_of(offset: int, spans: List[Tuple[int, int, int]]) -> int:
    for number, start, end in spans:
        if start <= offset < end:
            return number
    return spans[-1][0] if spans else 1


def _parse_with_toa(doc: Document, rows: List[_Row], toa_pages: List[int]) -> Optional[Parsed]:
    fields = [f for f in (_row_fields(r) for r in rows) if f]
    if len(fields) < 2:
        return None

    # body text = every page that is not part of the table, with page spans
    body_parts: List[str] = []
    spans: List[Tuple[int, int, int]] = []
    pos = 0
    for page in doc.pages:
        if page.number in toa_pages:
            continue
        spans.append((page.number, pos, pos + len(page.text)))
        body_parts.append(page.text)
        pos += len(page.text) + 2
    body = "\n\n".join(body_parts)
    lines: List[Tuple[int, str]] = []
    cursor = 0
    for ln in body.split("\n"):
        lines.append((cursor, ln))
        cursor += len(ln) + 1

    # anchor: the line where each primary's own section starts (its heading)
    anchors: Dict[int, int] = {}
    taken: set = set()
    for f in fields:
        k1, k2 = _title_keys(f["title"])
        cit_norms = [_alnum(c) for c in f["citations"]]
        label = _serial_label(f["serial"])
        best: Optional[Tuple[int, int, int]] = None  # (score, -offset, offset)
        for off, ln in lines:
            if not ln.strip():
                continue
            low, norm = ln.lower(), _alnum(ln)
            score = 0
            if any(c and c in norm for c in cit_norms):
                score += 3
            if label.search(ln):
                score += 3
            if k1 and k1 in low and (not k2 or k2 in low):
                score += 2
            if score >= 3 and _is_heading_like(ln):
                score += 2
            if score >= 3 and (best is None or score > best[0] or (score == best[0] and off < best[2])):
                best = (score, -off, off)
        if best and best[2] not in taken:
            anchors[f["serial"]] = best[2]
            taken.add(best[2])

    order = sorted(anchors.items(), key=lambda kv: kv[1])
    segments: Dict[int, Tuple[int, int]] = {}
    for i, (serial, start) in enumerate(order):
        end = order[i + 1][1] if i + 1 < len(order) else len(body)
        segments[serial] = (start, end)

    primaries: List[RawCitation] = []
    authorities: List[Dict[str, Any]] = []
    meta: Dict[str, Dict[str, Any]] = {}
    total_secondary = 0
    for idx, f in enumerate(fields, start=1):
        seg = segments.get(f["serial"])
        pages_found: List[int] = []
        secondaries: List[Dict[str, Any]] = []
        excerpt_head = ""
        if seg:
            start, end = seg
            text = body[start:end]
            first_nl = text.find("\n")
            heading_end = first_nl if first_nl != -1 else len(text)
            pages_found = [n for n, s, e in spans if s < end and e > start]
            excerpt_head = _collapse(text[heading_end:heading_end + 600])
            own = {_alnum(c) for c in f["citations"]}
            seen: set = set()
            masked = _mask(text, _find_matches(text))
            for c, s, e in _merge_parallel(extract_with_offsets(text), text):
                if s < heading_end:
                    continue  # the heading's own citation
                parts = [_alnum(p) for p in c["raw_text"].split(" / ")]
                if any(p in own for p in parts) or tuple(parts) in seen:
                    continue
                seen.add(tuple(parts))
                lo = max(heading_end, s - 250)  # never reach back into the heading line
                window = text[lo: e + 250]
                secondaries.append({
                    "entry_type": "SECONDARY",
                    "cited_as": c["case_name"] or c["raw_text"],
                    "citation": c["raw_text"],
                    "found_in_primary_case": f"{f['title']} [Sr. No. {f['serial']}]",
                    "page_number": _page_of(start + s, spans),
                    "quoted_context": ("..." if lo > heading_end else "") + _collapse(window) + ("..." if e + 250 < len(text) else ""),
                    "role": _role(_sentence(text, masked, s, e)),
                    "status_flag": STATUS_OK,
                })
        total_secondary += len(secondaries)
        proposition = f["proposition"] or excerpt_head[:400] or f["title"]
        authorities.append({
            "entry_type": "PRIMARY",
            "serial_no": f["serial"],
            "case_name": sanitize_case_name(f["title"]),
            "citation": f["citation"],
            "court_forum": f["court"],
            "decision_date": f["date"],
            "page_found": pages_found,
            "claimed_proposition_summary": proposition,
            "secondary_citations_embedded": secondaries,
        })
        primaries.append(RawCitation(
            id=f"c{idx}", raw_text=f["citation"] or f["title"], case_name=sanitize_case_name(f["title"]), reporter=f["citation"],
            year=f["year"], court=f["court"], claimed_holding=proposition, serial_no=f["serial"]))  # type: ignore[typeddict-item]
        meta[f"c{idx}"] = {"serial": f["serial"], "raw_snippet": f["raw"], "pages": pages_found or f["toa_pages"],
                           "appearance": "PRIMARY_AUTHORITY", "name_source": "table",
                           "proposition_source": "table" if f["proposition"] else "body"}
    notes = []
    missing = [f["serial"] for f in fields if f["serial"] not in segments]
    if missing:
        notes.append("Could not find the body text for Sr. No. " + ", ".join(map(str, missing))
                     + "; their embedded citations (if any) are not listed.")
    return Parsed("toa", primaries, {"total_primary_authorities": len(authorities),
                                    "total_secondary_citations": total_secondary, "authorities": authorities}, notes, meta)


# ---------- flat fallback ----------

def _parse_flat(doc: Document, client=None) -> Parsed:
    text = doc.text
    spans, pos = [], 0
    for page in doc.pages:
        spans.append((page.number, pos, pos + len(page.text)))
        pos += len(page.text) + 2
    triples = extract_with_offsets(text)
    meta: Dict[str, Dict[str, Any]] = {}
    if triples:
        cites, pages, snippets, sources, locs, tabled = [], [], [], [], [], []
        said: List[List[Dict[str, Any]]] = []   # every mention's own proposition and where it is made (one authority can carry several)
        by_key: Dict[str, int] = {}
        for c, s_, e_ in triples:
            source = "text"
            if not c["case_name"]:
                guess = context_name(text, s_, e_)  # 'as laid down ... in Sunbeam Auto' + a later naked citation
                if guess:
                    c = RawCitation(**{**c, "case_name": guess})  # type: ignore[typeddict-item]
                    source = "context"
            loc = _location(text, spans, s_)
            key = _alnum(c["raw_text"])
            if key in by_key:   # the same authority cited again: one card, every place listed
                i = by_key[key]
                locs[i].append(loc)
                said[i].append({"claim": c["claimed_holding"], "locations": [loc]})
                if _page_of(s_, spans) not in pages[i]:
                    pages[i].append(_page_of(s_, spans))
                if not cites[i]["case_name"] and c["case_name"]:
                    cites[i] = RawCitation(**{**cites[i], "case_name": c["case_name"]})  # type: ignore[typeddict-item]
                old, new = cites[i]["claimed_holding"], c["claimed_holding"]
                if len(content_words(new, cites[i]["case_name"])) > len(content_words(old, cites[i]["case_name"])):
                    cites[i] = RawCitation(**{**cites[i], "claimed_holding": new})   # type: ignore[typeddict-item]  # the occurrence that says most wins
                continue
            by_key[key] = len(cites)
            line = text[text.rfind("\n", 0, s_) + 1: (text.find("\n", e_) if text.find("\n", e_) != -1 else len(text))]
            tabled.append("|" in line or "\t" in line)   # cited in a table row (the authorities table), not in prose
            cites.append(c)
            pages.append([_page_of(s_, spans)])
            snippets.append(_collapse(text[max(0, s_ - 80): e_ + 40]))
            sources.append(source)
            locs.append([loc])
            said.append([{"claim": c["claimed_holding"], "locations": [loc]}])
    else:
        cites = gemini_extract_citations(text, client=client)  # may raise APIUnavailable, as before
        pages = [[] for _ in cites]
        snippets = [c["raw_text"] for c in cites]
        sources = ["model" for _ in cites]
        locs = [[] for _ in cites]
        tabled = [False for _ in cites]
        said = [[] for _ in cites]
    primaries, authorities = [], []
    kept = [(scrub_noise(c), pg, snip, src, loc, tb, sd) for c, pg, snip, src, loc, tb, sd in zip(cites, pages, snippets, sources, locs, tabled, said)]
    kept = [k for k in kept if k[0] is not None]
    for i, (c, pg, snip, src, loc, tb, sd) in enumerate(kept, start=1):
        c = RawCitation(**{**c, "serial_no": i})  # type: ignore[typeddict-item]
        primaries.append(c)
        meta[c["id"]] = {"serial": i, "raw_snippet": snip, "pages": pg, "appearance": "PRIMARY_AUTHORITY",
                         "name_source": src, "proposition_source": "body", "in_table": tb, "location": (loc or [None])[0],
                         "locations": loc or [], "mention_claims": sd}
        authorities.append({
            "entry_type": "PRIMARY", "serial_no": i, "case_name": c["case_name"] or c["raw_text"],
            "citation": c["reporter"], "court_forum": c["court"], "decision_date": None, "page_found": pg,
            "claimed_proposition_summary": c["claimed_holding"], "secondary_citations_embedded": []})
    notes: List[str] = []  # no Table of Authorities is normal in practice: nothing to tell the user
    return Parsed("flat", primaries, {"total_primary_authorities": len(authorities),
                                     "total_secondary_citations": 0, "authorities": authorities}, notes, meta)


def _next_id(items: List[RawCitation]) -> str:
    top = [int(re.sub(r"\D", "", x["id"]) or 0) for x in items]
    return f"c{max(top + [0]) + 1}"


def _own_variants(c: RawCitation, m: Dict[str, Any]) -> List[Dict[str, Any]]:
    if m.get("variants"):
        return [dict(v) for v in m["variants"]]
    locs = [x for x in (m.get("locations") or [m.get("location")]) if x]
    return [{"citation": c["reporter"] or c["raw_text"], "locations": list(locs),
             "count": max(1, len(locs)), "in_table": m.get("name_source") == "table" or bool(m.get("in_table"))}]


def _proposition_words(text: str, name: str) -> set:
    return {w.lower() for w in content_words(text or "", name)}


def _other_propositions(members: List[RawCitation], lead_claim: str, name: str, meta: Dict[str, Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Every OTHER distinct proposition the brief cites this authority for, with where it is made. One authority is still one entity and one
    credit; each proposition gets its own verdict (QA 2026-10-21: Saw Pipes was cited for public policy AND liquidated damages, and only the
    longer claim was ever checked). Near-duplicates (the same point restated) are one proposition."""
    seen = [_proposition_words(lead_claim, name)]
    out: List[Dict[str, Any]] = []
    said: List[Dict[str, Any]] = []
    for c in members:
        m = meta.get(c["id"], {}) or {}
        said += m.get("mention_claims") or [{"claim": c.get("claimed_holding") or "", "locations": list(m.get("locations") or [])}]
    for item in said:
        t = item.get("claim") or ""
        words = _proposition_words(t, name)
        if len(words) < 4:
            continue
        if any(len(words & s) / max(1, min(len(words), len(s))) >= 0.8 for s in seen if s):
            continue
        seen.append(words)
        out.append({"claim": t, "locations": [l for l in item.get("locations") or [] if l]})
    return out


def cluster_entities(parsed: Parsed) -> Parsed:
    """Merge every raw mention of one dispute into ONE authority (see src/entities.py). The surviving citation is the
    most-cited variant (table-sourced on ties); all variants, with where each is cited, travel in meta['variants']."""
    cites = parsed.citations
    raw = len(cites)
    groups = cluster_indices([(c["case_name"], c["reporter"]) for c in cites])
    flat = parsed.hierarchy == "flat"
    out: List[RawCitation] = []
    meta: Dict[str, Dict[str, Any]] = {}
    auth_by_serial = {a["serial_no"]: a for a in parsed.authorities["authorities"]}
    authorities: List[Dict[str, Any]] = []
    for n, group in enumerate(groups, start=1):
        members = [cites[i] for i in group]
        variants: List[Dict[str, Any]] = []
        for c in members:
            for v in _own_variants(c, parsed.meta.get(c["id"], {})):
                same = next((x for x in variants if _alnum(x["citation"]) == _alnum(v["citation"])), None)
                if same:
                    same["locations"] += [l for l in v["locations"] if l not in same["locations"]]
                    same["count"] += v["count"]
                    same["in_table"] = same["in_table"] or v["in_table"]
                else:
                    variants.append(v)
        variants.sort(key=lambda v: (-v["count"], not v["in_table"]))   # stable: first-seen wins the rest
        lead = next(c for c in members if _alnum(c["reporter"] or c["raw_text"]) == _alnum(variants[0]["citation"]))
        name = max((c["case_name"] for c in members), key=lambda x: len(x or ""), default="")
        claim = max((c["claimed_holding"] for c in members),
                    key=lambda t: len(content_words(t, name)) if t else -1, default="")
        merged = RawCitation(**{**lead, "case_name": name, "claimed_holding": claim})   # type: ignore[typeddict-item]
        if flat:
            merged = RawCitation(**{**merged, "serial_no": n})   # type: ignore[typeddict-item]
        m = dict(parsed.meta.get(lead["id"], {}))
        locs: List[Dict[str, Optional[int]]] = []
        pages: List[int] = []
        for c in members:
            mc = parsed.meta.get(c["id"], {})
            locs += [l for l in (mc.get("locations") or []) if l not in locs]
            pages += [p for p in (mc.get("pages") or []) if p not in pages]
        m.update(variants=variants, locations=locs or m.get("locations") or [], pages=pages or m.get("pages") or [],
                 mentions=sum(v["count"] for v in variants), propositions=_other_propositions(members, claim, name, parsed.meta))
        if locs:
            m["location"] = locs[0]
        if flat:
            m["serial"] = n
        out.append(merged)
        meta[merged["id"]] = m
        a = dict(auth_by_serial.get(lead.get("serial_no"), {}))
        if a:
            a.update(case_name=name or a.get("case_name"), citation=merged["reporter"], claimed_proposition_summary=claim)
            a["serial_no"] = merged["serial_no"]
            if len(variants) > 1:
                a["citation_variants"] = [v["citation"] for v in variants]
            authorities.append(a)
    if not authorities:
        authorities = parsed.authorities["authorities"]
    return Parsed(parsed.hierarchy, out, {**parsed.authorities, "total_primary_authorities": len(out),
                                          "authorities": authorities}, parsed.notes, meta, raw_mentions=raw)


def parse_compilation(doc: Document, client=None) -> Parsed:
    """Parse a document into primary authorities (to verify) and embedded secondary citations (recorded)."""
    rows, toa_pages = _find_rows(doc)
    parsed = _parse_with_toa(doc, rows, toa_pages) if len(rows) >= 2 else None
    return cluster_entities(parsed or _parse_flat(doc, client))


def parse_text(text: str, client=None) -> Parsed:
    return parse_compilation(pages_from_text(text), client)


# ---------- compilation + accompanying brief ----------

def _sentences_by_page(doc: Document) -> List[Tuple[int, str, int]]:
    """(page number, sentence, offset in doc.text) for every sentence of the document."""
    out: List[Tuple[int, str, int]] = []
    pos = 0
    for page in doc.pages:
        text = page.text
        masked = _mask(text, _find_matches(text))
        bounds = [0] + [m.end() for m in _BOUNDARY.finditer(masked)] + [len(text)]
        for i in range(len(bounds) - 1):
            raw = text[bounds[i]:bounds[i + 1]]
            sentence = _collapse(raw)
            if sentence:
                out.append((page.number, sentence, pos + bounds[i] + (len(raw) - len(raw.lstrip()))))
        pos += len(page.text) + 2
    return out


def _mention_test(c: RawCitation):
    """A predicate: does a sentence of the brief refer to this authority (by citation, by both party names, or
    by its private party's distinctive name, acronyms spelled out)?"""
    from src.acronyms import expand_name
    from src.retriever import citation_variants
    cit_norms = [n for n in (_alnum(v) for v in citation_variants(c["reporter"])) if len(n) >= 8]
    sides = split_parties(c["case_name"]) or [c["case_name"]]
    side_keys = []
    for side in sides:
        side_keys.append({k for k in (_key(v) for v in expand_name(side)) if k})
    # A lone distinctive name may stand for the case only when the other side is generic (Union of India,
    # a State, a tax commissioner, an acronym). Two named parties need both names to match.
    def generic(side: str) -> bool:
        return len(expand_name(side)) > 1 or bool(re.match(r"(?i)^(the\s+)?(union of india|state of|commissioner|government|govt)", side))
    named = [side for side in sides if not generic(side)]
    private_key = _key(named[0]) if len(named) == 1 and len(sides) == 2 else ""

    def mentions(sentence: str) -> bool:
        norm, low = _alnum(sentence), sentence.lower()
        if any(n in norm for n in cit_norms):
            return True
        if len(side_keys) == 2 and all(any(re.search(rf"\b{re.escape(k)}\b", low) for k in keys) for keys in side_keys):
            return True
        return len(private_key) >= 6 and bool(re.search(rf"\b{re.escape(private_key)}\b", low))

    return mentions


def merge_with_brief(compilation: Parsed, brief: Document, client=None) -> Parsed:
    """Combine a compilation's authorities with the brief that applies them. Each primary's proposition becomes
    the brief sentence(s) that mention it (so Misquoted can be judged against what the party actually argued);
    an authority the brief never mentions keeps the grid's proposition. Citations the brief cites that are not in
    the compilation are added as primaries."""
    from src.retriever import citation_variants
    sentences = _sentences_by_page(brief)
    brief_text = brief.text
    spans, pos = [], 0
    for page in brief.pages:
        spans.append((page.number, pos, pos + len(page.text)))
        pos += len(page.text) + 2
    auth_by_serial = {a["serial_no"]: a for a in compilation.authorities["authorities"]}
    meta = {k: dict(v) for k, v in compilation.meta.items()}
    updated: List[RawCitation] = []
    for c in compilation.citations:
        test = _mention_test(c)
        hits = [(pg, s, off) for pg, s, off in sentences if test(s)]
        if hits:
            claim = clip_sentence(" ".join(s for _, s, _ in hits[:3]), 600)
            c = RawCitation(**{**c, "claimed_holding": claim})  # type: ignore[typeddict-item]
            locs = [_location(brief_text, spans, off) for _, _, off in hits]
            meta[c["id"]].update(proposition_source="brief", brief_pages=sorted({pg for pg, _, _ in hits}),
                                 location=locs[0], locations=locs)
            serial = c.get("serial_no")
            if serial in auth_by_serial:
                auth_by_serial[serial]["claimed_proposition_summary"] = claim
        updated.append(c)
    known = {n for c in updated for n in (_alnum(v) for v in citation_variants(c["reporter"]))}
    tests = [_mention_test(c) for c in updated]
    next_serial = max([c.get("serial_no") or 0 for c in updated] + [0]) + 1
    added = 0
    added_at: Dict[str, str] = {}
    for c, s_, e_ in extract_with_offsets(brief_text):
        norm = _alnum(c["raw_text"])
        if norm in added_at:   # cited again in the brief: same card, another place
            meta[added_at[norm]].setdefault("locations", []).append(_location(brief_text, spans, s_))
            continue
        if norm in known:
            continue
        if not c["case_name"]:
            guess = context_name(brief_text, s_, e_)
            if guess:
                c = RawCitation(**{**c, "case_name": guess})  # type: ignore[typeddict-item]
        owner = next((u for u, t in zip(updated, tests) if c["case_name"] and t(c["case_name"])), None)
        if owner is not None:   # the brief names an authority that is already in the compilation
            if same_entity(c["case_name"], c["reporter"], owner["case_name"], owner["reporter"]):
                om = meta[owner["id"]]   # ...under another citation string: one entity, a variant to reconcile
                variants = om.setdefault("variants", _own_variants(owner, om))
                loc = _location(brief_text, spans, s_)
                hit = next((v for v in variants if _alnum(v["citation"]) == norm), None)
                if hit:
                    hit["locations"].append(loc)
                    hit["count"] += 1
                else:
                    variants.append({"citation": c["reporter"] or c["raw_text"], "locations": [loc], "count": 1, "in_table": False})
            continue
        known.add(norm)
        cid = _next_id(updated)
        c = RawCitation(**{**c, "id": cid, "serial_no": next_serial})  # type: ignore[typeddict-item]
        updated.append(c)
        meta[cid] = {"serial": next_serial, "raw_snippet": _collapse(brief_text[max(0, s_ - 80): e_ + 40]),
                     "pages": [], "brief_pages": [_page_of(s_, spans)], "appearance": "PRIMARY_AUTHORITY",
                     "name_source": "brief", "proposition_source": "brief", "location": _location(brief_text, spans, s_),
                     "locations": [_location(brief_text, spans, s_)]}
        added_at[norm] = cid
        auth_by_serial[next_serial] = {
            "entry_type": "PRIMARY", "serial_no": next_serial, "case_name": c["case_name"] or c["raw_text"],
            "citation": c["reporter"], "court_forum": c["court"], "decision_date": None, "page_found": [],
            "claimed_proposition_summary": c["claimed_holding"], "secondary_citations_embedded": []}
        next_serial += 1
        added += 1
    authorities = sorted(auth_by_serial.values(), key=lambda a: a["serial_no"])
    notes = list(compilation.notes)
    if added:
        notes.append(f"{added} authorit{'y' if added == 1 else 'ies'} cited only in the brief were added.")
    return cluster_entities(Parsed(compilation.hierarchy, updated, {
        "total_primary_authorities": len(authorities),
        "total_secondary_citations": compilation.authorities["total_secondary_citations"],
        "authorities": authorities}, notes, meta))
