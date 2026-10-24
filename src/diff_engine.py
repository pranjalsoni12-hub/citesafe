"""Deterministic quote grounding: where in the judgment do the brief's words sit, how closely do they match, and what changed.

Local CPU only, standard library only, no model call. Same input, same output.

* `best_match(quote, judgment)`  - the passage of the judgment closest to a quoted span, with a word-level similarity ratio.
* `classify_quote(ratio)`        - verbatim (>= 0.95), altered (0.40 - 0.95) or distorted (< 0.40).
* `word_diff(brief, source)`     - a word-level redline: `ops` for the UI and an escaped `diff_html`.
* `anchor_of(text, offset)`      - paragraph and line of a position in the judgment.
* `holding_snippet(...)`         - the passage that best covers an unquoted claim, for a side-by-side grounding box.

Words are compared case-, punctuation- and quote-style-insensitively; the redline shows each side's own spelling. A quote's
status is EVIDENCE for the reader. Whether a card is Misquoted stays with verifier.rubric_verdict.
"""
import difflib
import html
import re
from collections import Counter, defaultdict
from dataclasses import dataclass
from typing import Dict, List, Optional, Sequence, Set, Tuple

VERBATIM_AT = 0.95
ALTERED_AT = 0.40
MAX_CANDIDATES = 6          # coarse windows refined with SequenceMatcher
MAX_SNIPPET_CHARS = 480

_TRANS = str.maketrans({"‘": "'", "’": "'", "“": '"', "”": '"', "–": "-", "—": "-", " ": " "})
_WORD = re.compile(r"\S+")
_NONWORD = re.compile(r"[^a-z0-9]")

DEL_CLASS = "diff-del bg-red-100 text-red-700 line-through px-1 rounded"
INS_CLASS = "diff-ins bg-emerald-100 text-emerald-800 underline font-medium px-1 rounded"


@dataclass
class Token:
    norm: str      # what is compared: lower case, letters and digits only
    text: str      # what is shown: the writer's own spelling, punctuation attached
    start: int     # character span in the source string
    end: int


def tokenize(text: str) -> List[Token]:
    """Whitespace-separated words; punctuation stays attached for display but never counts as a difference. Tokens that are
    only punctuation (a dash, a bullet) are dropped."""
    out: List[Token] = []
    source = (text or "").translate(_TRANS)   # same length as the input: the character offsets stay valid
    for m in _WORD.finditer(source):
        norm = _NONWORD.sub("", m.group().lower())
        if norm:
            out.append(Token(norm, m.group(), m.start(), m.end()))
    return out


def classify_quote(ratio: float) -> str:
    """'verbatim' | 'altered' | 'distorted'."""
    if ratio >= VERBATIM_AT:
        return "verbatim"
    return "altered" if ratio >= ALTERED_AT else "distorted"


@dataclass
class Match:
    ratio: float
    start: int            # character span of the matched passage in the judgment
    end: int
    passage: str
    tokens: List[Token]   # the judgment's tokens inside the passage


def _ratio(a: Sequence[str], b: Sequence[str]) -> float:
    return difflib.SequenceMatcher(None, a, b, autojunk=False).ratio() if a and b else 0.0


def best_match(quote: str, judgment: str) -> Optional[Match]:
    """The passage of `judgment` closest to `quote` and its word-level similarity (0-1). Coarse-to-fine: an inverted index of the
    quote's words scores buckets of the judgment cheaply, then the best few windows are compared exactly."""
    q = tokenize(quote)
    j = tokenize(judgment)
    if not q or not j:
        return None
    qn = [t.norm for t in q]
    jn = [t.norm for t in j]
    n = len(qn)
    wanted = set(qn)
    step = max(1, n // 2)
    buckets: Dict[int, int] = defaultdict(int)
    for pos, word in enumerate(jn):
        if word in wanted:
            buckets[pos // step] += 1
    if not buckets:
        return Match(0.0, j[0].start, j[min(len(j), n) - 1].end, judgment[j[0].start: j[min(len(j), n) - 1].end], j[:n])
    scored = sorted(buckets, key=lambda b: (-(buckets[b] + buckets.get(b + 1, 0)), b))[:MAX_CANDIDATES]
    slack = max(3, n // 4)
    best: Optional[Tuple[float, int, int]] = None
    for b in scored:
        lo = max(0, b * step - slack)
        hi = min(len(j), b * step + 2 * step + n + slack)
        window = jn[lo:hi]
        blocks = [blk for blk in difflib.SequenceMatcher(None, qn, window, autojunk=False).get_matching_blocks() if blk.size]
        if not blocks:
            continue
        first, last = lo + blocks[0].b, lo + blocks[-1].b + blocks[-1].size
        if last - first > 2 * n:   # sparse matches scattered over a long stretch: keep the densest n-word window instead
            first = max(lo, min(lo + blocks[0].b, hi - n))
            last = min(hi, first + n + slack)
        r = _ratio(qn, jn[first:last])
        if best is None or (r, -first) > (best[0], -best[1]):
            best = (r, first, last)
    if best is None:
        return None
    r, first, last = best
    toks = j[first:last]
    return Match(round(r, 4), toks[0].start, toks[-1].end, judgment[toks[0].start: toks[-1].end], toks)


def word_diff(brief: str, source: str) -> Tuple[List[Dict[str, str]], str]:
    """(ops, diff_html). `source` is the judgment's passage. Words only in the judgment are deleted (omitted by counsel), words only in
    the brief are inserted (added by counsel), identical words are plain. Every string is HTML-escaped before it is wrapped."""
    a, b = tokenize(brief), tokenize(source)
    sm = difflib.SequenceMatcher(None, [t.norm for t in a], [t.norm for t in b], autojunk=False)
    ops: List[Dict[str, str]] = []

    def add(op: str, tokens: Sequence[Token]) -> None:
        text = " ".join(t.text for t in tokens)
        if not text:
            return
        if ops and ops[-1]["op"] == op:
            ops[-1]["text"] += " " + text
        else:
            ops.append({"op": op, "text": text})

    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            add("equal", a[i1:i2])
            continue
        add("del", b[j1:j2])    # in the judgment, not in the brief
        add("ins", a[i1:i2])    # in the brief, not in the judgment
    return ops, ops_to_html(ops)


# Words whose change alters a legal rule, not merely its phrasing (2026-10-24: a green card whose quotation paraphrased the holding showed a
# messy redline). Negation is compared by COUNT ('only for X, and not for Y' == 'not available for Y'), modals by SET (may -> shall), numbers by
# SET (30 days -> 90 days). Exclusivity words ('only', 'unless') are left out: rephrasing uses them constantly and the verdict already rests on
# the substance; an inversion is the rubric's job (Misquoted), never this check's.
_NEGATION = {"not", "no", "never", "nor", "cannot", "neither", "nothing", "none"}
_MODAL = {"shall", "may", "must", "should", "can", "cannot", "will", "need", "might", "could", "would"}


_SENTENCE_STOP = re.compile(r"[.!?;:]\s+")


def _core(ops: Sequence[Dict[str, str]]) -> List[Dict[str, str]]:
    """The ops minus the judgment's whole sentences before and after the quoted span (a passage is wider than the quote). A leading or
    trailing omission inside the quoted sentence is kept: it can be the very 'not' the quotation left out."""
    out = [dict(o) for o in ops]
    if out and out[0]["op"] == "del":
        parts = _SENTENCE_STOP.split(out[0]["text"] + " ")
        tail = parts[-1].strip()
        if tail:
            out[0]["text"] = tail
        else:
            out.pop(0)
    if out and out[-1]["op"] == "del":
        last = out[-1]["text"].lstrip()
        m = _SENTENCE_STOP.search(last + " ")
        if last[:1].isupper() or (m and not last[:m.start()].strip()):
            out.pop()                                  # a new sentence of the judgment after the quote ends
        elif m:
            out[-1]["text"] = last[:m.start()].strip()  # the rest of the quoted sentence only
    return out


def operator_change(ops: Sequence[Dict[str, str]]) -> bool:
    """True when the brief's quotation and the judgment differ in a word that changes the rule: a negation (by count), a modal or a number."""
    core = _core(ops)
    brief = [w for o in core if o["op"] != "del" for w in (_NONWORD.sub("", x.lower()) for x in o["text"].split()) if w]
    court = [w for o in core if o["op"] != "ins" for w in (_NONWORD.sub("", x.lower()) for x in o["text"].split()) if w]
    if sum(w in _NEGATION for w in brief) != sum(w in _NEGATION for w in court):
        return True
    if {w for w in brief if w in _MODAL} != {w for w in court if w in _MODAL}:
        return True
    return _numbers(brief) != _numbers(court)


# Numbers written as words count as numbers ('within two weeks' quoted as 'within four weeks' is a change of the rule; golden baseline
# 2026-10-25, CS-B11), and '2' and 'two' are the same number. 'one' is left out: 'a month' / 'one month' is rephrasing, not a rule change.
_UNITS = {w: i for i, w in enumerate(("zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve",
                                       "thirteen", "fourteen", "fifteen", "sixteen", "seventeen", "eighteen", "nineteen"))}
_TENS = {w: 10 * i for i, w in enumerate(("", "", "twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety")) if w}
_SCALES = {"hundred": "100", "thousand": "1000", "lakh": "100000", "lakhs": "100000", "crore": "10000000", "crores": "10000000"}


def _number(word: str) -> Optional[str]:
    """The canonical digits of a number token ('four' -> '4', 'twentyfive' (from 'twenty-five') -> '25', '30' -> '30'); None otherwise."""
    if word.isdigit():
        return str(int(word))
    if word in _SCALES:
        return _SCALES[word]
    if word in _UNITS and word != "one":
        return str(_UNITS[word])
    for tens, value in _TENS.items():
        if word == tens:
            return str(value)
        rest = word[len(tens):] if word.startswith(tens) else None
        if rest and rest in _UNITS and 0 < _UNITS[rest] < 10:
            return str(value + _UNITS[rest])
    return None


def _numbers(words: Sequence[str]) -> Set[str]:
    return {n for n in (_number(w) for w in words) if n is not None}


def ops_to_html(ops: Sequence[Dict[str, str]]) -> str:
    parts = []
    for o in ops:
        text = html.escape(o["text"], quote=True)
        if o["op"] == "del":
            parts.append(f'<del class="{DEL_CLASS}">{text}</del>')
        elif o["op"] == "ins":
            parts.append(f'<ins class="{INS_CLASS}">{text}</ins>')
        else:
            parts.append(text)
    return " ".join(parts)


_PARA_MARK = re.compile(r"(?m)^[ \t]*(?:\((\d{1,3})\)|(\d{1,3})[.)])[ \t]+(?=\S)")
_HEADING_WORDS = ("ORDER", "JUDGMENT", "CONCLUSIONS?", "HELD", "SUBMISSIONS", "FACTS", "FINDINGS", "ANALYSIS", "DISCUSSION")


def _spaced(word: str) -> str:
    """'JUDGMENT' also as the letter-spaced 'J U D G M E N T' some courts print."""
    return " ?".join(re.findall(r"[A-Z]\??", word))


_HEADING = re.compile(r"(?m)^[ \t]*(" + "|".join(_spaced(w) for w in _HEADING_WORDS) + r")[ \t]*[:.\-]?[ \t]*$")
HEADING_LOOKBACK = 1500
_BANDS = ((0.10, "Near Beginning"), (0.40, "First Half"), (0.60, "Middle"), (0.90, "Second Half"))


def anchor_of(text: str, offset: int, court: Optional[str] = None) -> Dict[str, Optional[object]]:
    """{'para', 'line', 'court', 'heading', 'relative'}.
    * numbered judgment: para = the last printed paragraph number before `offset` ('(15) ...', '15. ...'), line = the line inside it;
    * no numbers but a structural heading (ORDER, JUDGMENT, CONCLUSION, HELD, SUBMISSIONS...) within 1,500 characters behind: `heading`, line counted
      from the heading (1 = the first line under it);
    * neither: `relative` position in the document (Near Beginning ... Near Conclusion) and the line in the document."""
    text = text or ""
    offset = max(0, min(offset, len(text)))
    marks = [m for m in _PARA_MARK.finditer(text[:offset + 8]) if m.start() <= offset]   # +8: a marker right before the offset needs its lookahead
    if marks:
        m = marks[-1]
        return {"para": int(m.group(1) or m.group(2)), "line": text.count("\n", m.start(), offset) + 1, "court": court, "heading": None, "relative": None}
    window_start = max(0, offset - HEADING_LOOKBACK)
    heads = list(_HEADING.finditer(text[window_start:offset]))
    if heads:
        h = heads[-1]
        return {"para": None, "line": text.count("\n", window_start + h.end(), offset), "court": court,
                "heading": re.sub(r"\s", "", h.group(1)), "relative": None}
    frac = offset / len(text) if text else 0.0
    relative = next((name for limit, name in _BANDS if frac < limit), "Near Conclusion")
    return {"para": None, "line": text.count("\n", 0, offset) + 1, "court": court, "heading": None, "relative": relative}


def anchor_label(a: Optional[Dict[str, object]]) -> str:
    """The one printed form: 'Para 3, Line 1' | 'Heading: [ORDER], Line 4' | 'Unnumbered (Near Conclusion), Line 212'."""
    if not a:
        return ""
    line = f"Line {a['line']}" if a.get("line") else ""
    if a.get("para"):
        head = f"Para {a['para']}"
    elif a.get("heading"):
        head = f"Heading: [{a['heading']}]"
    elif a.get("relative"):
        head = f"Unnumbered ({a['relative']})"
    else:
        head = ""
    return ", ".join(x for x in (head, line) if x)


# ---- sentence snapping ----
_ABBREV_TAIL = re.compile(
    r"(?:^|[\s(\[\"'])(?:v|vs|ltd|co|ors|sec|secs|art|arts|no|nos|para|paras|anr|govt|pvt|dr|mr|mrs|ms|smt|shri|addl|corp|rs|cr|st|inc|jt|hon|dept|"
    r"etc|viz|cf|i\.e|e\.g)\.$", re.I)
_INITIALS_TAIL = re.compile(r"(?:^|[\s(\[\"'])(?:[A-Za-z]\.)+$")          # U.P.  S.C.C.  A.
_NEXT_OPENS = re.compile(r"[A-Z0-9\"'\u201c\u2018(\[]")
SNAP_BACK = 120
SNAP_FORWARD = 360


def _is_boundary(text: str, i: int) -> bool:
    """Is text[i] the end of a sentence? A full stop, ? or ! followed by a capital / digit / opening quote or bracket and not closing an abbreviation or
    initials; or the first line break of a blank line."""
    c = text[i]
    if c == "\n":
        return text[i: i + 2] == "\n\n"
    if c not in ".?!":
        return False
    j = i + 1
    if j < len(text):    # a full stop that ends the text is a boundary; elsewhere a capital, digit or opening quote must follow
        if not text[j].isspace():
            return False
        while j < len(text) and text[j].isspace():
            j += 1
        if j < len(text) and not _NEXT_OPENS.match(text[j]):
            return False
    if c == ".":
        tail = text[max(0, i - 14): i + 1]
        if _ABBREV_TAIL.search(tail) or _INITIALS_TAIL.search(tail):
            return False
    return True


def snap_to_sentences(text: str, start: int, end: int, back: int = SNAP_BACK, forward: int = SNAP_FORWARD) -> Tuple[int, int, bool, bool]:
    """(start, end, lead_ellipsis, trail_ellipsis): `start` moved back to the beginning of its sentence and `end` forward to the end of its sentence.
    No clean boundary within `back` characters behind the start (or `forward` ahead of the end) leaves that edge where it was and flags an ellipsis,
    so the passage always reads as an extract, never as a sentence that begins or stops in the middle."""
    n = len(text)
    s, lead = start, True
    if start <= 0:
        s, lead = 0, False
    else:
        for i in range(start - 1, max(-1, start - back - 1), -1):
            if _is_boundary(text, i):
                s, lead = i + 1, False
                while s < n and text[s].isspace():
                    s += 1
                break
        else:
            if start - back <= 0:        # looked all the way back to the top of the text: the passage opens the document
                s, lead = len(text[:start]) - len(text[:start].lstrip()), False
    e, trail = end, True
    if end >= n:
        e, trail = n, False
    else:
        for i in range(max(end - 1, 0), min(n, end + forward)):
            if _is_boundary(text, i):
                e, trail = i + 1, False
                break
    return s, e, lead, trail


def holding_snippet(judgment: str, terms: Set[str], hint: Optional[str] = None,
                    window_words: int = 70) -> Optional[Dict[str, object]]:
    """The passage of the judgment that best covers an unquoted claim: {'snippet', 'start', 'end', 'coverage'} or None. `terms` are the claim's
    distinctive word stems (first 6 letters). A `hint` quote the model said drove its answer is preferred when it really is in the judgment."""
    j = tokenize(judgment)
    if not j or not terms:
        return None
    if hint:
        m = best_match(hint, judgment)
        if m and m.ratio >= 0.9:
            return _result(judgment, m.start, m.end, m.start, 1.0)
    stems = [t.norm[:6] for t in j]
    step = max(1, window_words // 2)
    best: Optional[Tuple[float, int]] = None
    for i in range(0, max(1, len(j) - 1), step):
        w = stems[i: i + window_words]
        cov = len(terms & set(w)) / len(terms)
        if best is None or cov > best[0]:
            best = (cov, i)
    if best is None or best[0] < 0.3:
        return None
    cov, i = best
    hits = [k for k in range(i, min(len(j), i + window_words)) if stems[k] in terms]
    return _result(judgment, j[hits[0]].start, j[hits[-1]].end, j[hits[0]].start, round(cov, 2))


_LEADING_MARK = re.compile(r"^(?:\(\d{1,3}\)|\d{1,3}[.)])\s+")


def sentence_spans(text: str) -> List[Tuple[int, int]]:
    """(start, end) of every sentence of `text` (abbreviation- and initials-aware, blank lines end a sentence), whitespace trimmed."""
    spans: List[Tuple[int, int]] = []
    n, start = len(text), 0
    for i in range(n):
        if _is_boundary(text, i):
            end = i + 1 if text[i] != "\n" else i
            if text[start:end].strip():
                spans.append((start + len(text[start:end]) - len(text[start:end].lstrip()), end))
            start = i + 1
    if text[start:].strip():
        spans.append((start + len(text[start:]) - len(text[start:].lstrip()), n))
    return spans


def _cut_to_limit(body: str, limit: int) -> Tuple[str, bool]:
    """`body` cut to at most `limit` characters at the best edge: the last complete sentence if there is one in the second half of the allowance, else the
    last clause break (; : ,), else the last whole word. The flag says the cut fell inside a sentence (an ellipsis is due)."""
    floor = int(limit * 0.35)
    for i in range(min(limit, len(body)) - 1, floor, -1):
        if _is_boundary(body, i):
            return body[: i + 1].rstrip(), False
    for i in range(min(limit, len(body)) - 1, floor, -1):
        if body[i] in ";:,":
            return body[: i + 1], True
    return body[:limit].rsplit(" ", 1)[0], True


def extract_passage(text: str, start: int, end: int, limit: int = MAX_SNIPPET_CHARS) -> str:
    """The passage `text[start:end]` widened to whole sentences, whitespace collapsed, the paragraph number dropped, an ellipsis on any edge that is
    not a clean sentence boundary; over the length limit it is cut at a sentence end (else a clause break), never at an arbitrary character."""
    s, e, lead, trail = snap_to_sentences(text, start, end)
    body = _LEADING_MARK.sub("", " ".join(text[s:e].split()))
    if len(body) > limit:
        body, cut_inside = _cut_to_limit(body, limit)
        trail = trail or cut_inside
        if not cut_inside:
            trail = False
    return ("... " if lead else "") + body + (" ..." if trail else "")


def _result(text: str, start: int, end: int, at: int, coverage: float) -> Dict[str, object]:
    """`at` is where the matched words begin: the anchor is read there (the sentence start may be the paragraph marker itself)."""
    return {"snippet": extract_passage(text, start, end), "start": at, "end": end, "coverage": coverage}


def change_summary(ops: List[Dict[str, str]], limit: int = 4) -> str:
    """One line a reader takes in at a glance: "2 changes: 'narrow or' omitted; 'a' added" (omitted = in the judgment, missing from the quote;
    added = in the quote, not in the judgment). '' when nothing differs."""
    changes = [(o.get("op"), " ".join((o.get("text") or "").split())) for o in ops or [] if o.get("op") in ("del", "ins") and (o.get("text") or "").strip()]
    if not changes:
        return ""
    parts = [f"'{t}' {'omitted' if op == 'del' else 'added'}" for op, t in changes[:limit]]
    more = f"; and {len(changes) - limit} more" if len(changes) > limit else ""
    return f"{len(changes)} change{'s' if len(changes) != 1 else ''}: " + "; ".join(parts) + more
