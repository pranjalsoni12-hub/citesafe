"""Document Hygiene & Polish: a read-only, deterministic pass over the brief itself (no model, no network, no cost, no rewriting).

Four scanners, each finding = {kind, severity, text, location, suggestion}:
  * ai_artifact       leftovers of a drafting assistant ("Here is the draft", "As an AI model", markdown fences / headings / bold);
  * placeholder       "[insert date]", "[Client Name]", "[●]", TODO, lorem ipsum;
  * nomenclature      one party term capitalised both ways ("Claimant" / "claimant"), mixed or malformed "Hon'ble";
  * statute_format    "Section 16 clause 3" -> "Section 16(3)", "Sec. 34" / "u/s 11" -> "Section ...", "of Constitution" -> "of the Constitution".
Text quoted from a judgment (inside quotation marks) is never an artifact. Findings are suggestions for counsel; the brief is never edited.
"""
import re
from collections import Counter
from typing import Dict, List, Optional

from src.diff_engine import anchor_label, anchor_of

MAX_FINDINGS = 100
Finding = Dict[str, Optional[str]]

_QUOTED = re.compile(r"\"[^\"\n]{3,400}\"|“[^”\n]{3,400}”|(?<![\w])'[^'\n]{6,200}'(?![\w])")
_ARTIFACTS = [re.compile(p, re.I) for p in (
    r"\bas an ai(?:\s+language)?\s+model\b", r"\bhere(?:'s| is| are)\s+(?:the|a|your|an)\s+(?:revised|updated|final|draft|improved|rewritten|polished)?\s*"
    r"(?:draft|version|submission|submissions|argument|arguments|ground|grounds|brief|response)\b",
    r"\bI\s+(?:cannot|can't|can not|am unable to)\s+(?:assist|help|provide|give|offer|answer)\b", r"\b(?:certainly|sure|of course)[!,]\s+here\b",
    r"\bI hope this helps\b", r"\bas of my (?:last )?(?:knowledge|training)\b", r"\blet me know if you (?:need|would like|want)\b",
    r"```", r"(?m)^[ \t]{0,3}#{1,6}[ \t]+\S", r"\*\*[^*\n]{1,120}\*\*")]
_PLACEHOLDERS = [re.compile(p, re.I) for p in (
    r"\[(?:insert|enter|add|client|party|your|case|amount|date|name|annexure|petitioner|respondent|claimant|applicant)\b[^\]\n]{0,60}\]",
    r"\[\s*●\s*\]", r"\bTODO\b", r"\bXXX+\b", r"\blorem ipsum\b")]

_PARTY_TERMS = ("claimant", "respondent", "appellant", "petitioner", "defendant", "plaintiff", "applicant")
_HONBLE = re.compile(r"\bHon(?:['’`]ble|ourable|orable|ble)\b|\bHon\s+ble\b")
_MALFORMED_HONBLE = re.compile(r"^Hon(?:ble|`ble)$|^Hon\s+ble$")

_SEC = r"(?:Section|Sec\.?|S\.|u/s\.?)"
_STATUTE = [
    (re.compile(rf"(?<![A-Za-z.]){_SEC}\s*(\d+[A-Z]?)\s*,?\s*(?:clause|sub-?\s?section|sub\s?clause)\s*\(?(\d+|[a-z])\)?", re.I),
     lambda m: f"Section {m.group(1)}({m.group(2)})"),
    (re.compile(r"(?<![A-Za-z.])(?:Sec\.|u/s\.?|U/S\.?|S\.)\s*(\d+[A-Z]?(?:\(\w+\))*)"), lambda m: f"Section {m.group(1)}"),
    (re.compile(r"\b(?:Article|Section|Rule|Order|Clause)\s+[\dIVXLC]+[A-Za-z]?(?:\(\w+\))*\s+(of\s+)(?!the\b)(Constitution(?: of India)?\b|"
                r"(?:[A-Z][A-Za-z]+\s+){1,5}(?:Act|Code)\b)"), lambda m: f"{m.group(1)}the {m.group(2)}"),
    (re.compile(r"\bsub\s+(section|clause)\b", re.I), lambda m: f"sub-{m.group(1).lower()}"),
]


def _where(text: str, offset: int) -> Optional[str]:
    try:
        return anchor_label(anchor_of(text, offset)) or None
    except Exception:
        return None


def _add(out: List[Finding], seen: set, text: str, kind: str, severity: str, start: int, end: int, suggestion: str) -> None:
    span = text[start:end].strip()
    loc = _where(text, start)
    key = (kind, span, loc)
    if key in seen or not span:
        return
    seen.add(key)
    out.append({"kind": kind, "severity": severity, "text": span, "location": loc, "suggestion": suggestion})


def _in(spans: List, pos: int) -> bool:
    return any(a <= pos < b for a, b in spans)


def _artifacts(text: str, out: List[Finding], seen: set) -> None:
    quoted = [m.span() for m in _QUOTED.finditer(text)]
    for rx in _ARTIFACTS:
        for m in rx.finditer(text):
            if not _in(quoted, m.start()):
                _add(out, seen, text, "ai_artifact", "high", m.start(), m.end(), "Remove this leftover of a drafting tool before filing.")
    for rx in _PLACEHOLDERS:
        for m in rx.finditer(text):
            _add(out, seen, text, "placeholder", "high", m.start(), m.end(), "Fill in or delete this placeholder before filing.")


def _sentence_initial(text: str, pos: int) -> bool:
    before = text[:pos].rstrip(" \t“\"'(")
    return not before or before[-1] in ".!?:;\n"


def _nomenclature(text: str, out: List[Finding], seen: set) -> None:
    for term in _PARTY_TERMS:
        found = [m for m in re.finditer(rf"\b{term}s?\b", text, re.I) if not _sentence_initial(text, m.start())]
        forms = Counter(m.group(0)[0].isupper() for m in found)
        if len(forms) < 2:
            continue
        dominant_upper = forms[True] >= forms[False]
        want = term.capitalize() if dominant_upper else term
        for m in found:
            if m.group(0)[0].isupper() != dominant_upper:
                _add(out, seen, text, "nomenclature", "low", m.start(), m.end(),
                     f'Used as "{want}" elsewhere in this brief; keep one form.')
    found = list(_HONBLE.finditer(text))
    for m in found:
        if _MALFORMED_HONBLE.match(re.sub(r"\s+", " ", m.group(0))):
            _add(out, seen, text, "nomenclature", "medium", m.start(), m.end(), 'Write "Hon\'ble".')
    ok = Counter(m.group(0) for m in found if not _MALFORMED_HONBLE.match(re.sub(r"\s+", " ", m.group(0))))
    if len(ok) > 1:
        dominant = max(ok, key=lambda f: (ok[f], -min(m.start() for m in found if m.group(0) == f)))
        for m in found:
            if m.group(0) in ok and m.group(0) != dominant:
                _add(out, seen, text, "nomenclature", "low", m.start(), m.end(), f'"{dominant}" is used most in this brief; keep one spelling.')


def _statutes(text: str, out: List[Finding], seen: set) -> None:
    for rx, fix in _STATUTE:
        for m in rx.finditer(text):
            _add(out, seen, text, "statute_format", "low", m.start(), m.end(), f'Write "{fix(m)}".')


# ---------- model output (a Fortifier block, a Case Assist draft, a later-treatment summary): leaks and broken formatting ----------
_GENERATED = [
    ("literal_break", re.compile(r"\\[nrt]"), "A literal line-break escape was left in the text."),
    ("json_residue", re.compile(r"^\s*[{\[]|\{\s*\"\w+\"\s*:|\"\w+\"\s*:\s*[\"{\[]"), "Leftover JSON from the model's reply."),
    ("markdown_list", re.compile(r"(?m)^[ \t]*[-*•][ \t]+\S"), "A markdown list marker; a pleading uses numbered paragraphs."),
    ("doubled_word", re.compile(r"\b(?!(?:had|that)\b)([A-Za-z]+)\s+\1\b", re.I), "The same word twice in a row."),
]
_GENERATED_KINDS = ("ai_artifact", "placeholder") + tuple(k for k, _, _ in _GENERATED) + ("unbalanced_quote",)


def _blank(text: str, spans) -> str:
    """`text` with each span replaced by spaces (offsets kept)."""
    out = list(text)
    for a, b in spans:
        out[a:b] = " " * (b - a)
    return "".join(out)


def scan_generated(text: Optional[str], *, exempt=()) -> List[Finding]:
    """Findings in text a MODEL wrote for counsel: a drafting tool's leftovers ('As an AI model', fences, bold, headings), placeholders, a literal
    '\\n', JSON residue, markdown lists, a doubled word, an unbalanced quotation mark. Text taken verbatim from the judgment (`exempt`, e.g. the
    IndianKanoon excerpt) and anything inside quotation marks is never a finding (a judgment may say 'the the'). Deterministic; never raises."""
    text = text or ""
    if not text.strip():
        return []
    out: List[Finding] = []
    seen: set = set()
    try:
        unbalanced = text.count('"') % 2 == 1 or text.count("“") != text.count("”")
        spans = [(m.start(), m.end()) for e in exempt if (e or "").strip() for m in re.finditer(re.escape(e.strip()), text)]
        judgment_free = _blank(text, spans)   # JSON keys are quoted by nature: residue is looked for outside the judgment's words only
        clean = _blank(text, spans + [m.span() for m in _QUOTED.finditer(text)])
        for rx in _ARTIFACTS:
            for m in rx.finditer(clean):
                _add(out, seen, text, "ai_artifact", "high", m.start(), m.end(), "Remove this leftover of a drafting tool.")
        for rx in _PLACEHOLDERS:
            for m in rx.finditer(clean):
                _add(out, seen, text, "placeholder", "high", m.start(), m.end(), "Fill in or delete this placeholder.")
        for kind, rx, why in _GENERATED:
            for m in rx.finditer(judgment_free if kind == "json_residue" else clean):
                _add(out, seen, text, kind, "high" if kind in ("literal_break", "json_residue") else "medium", m.start(), max(m.end(), m.start() + 1), why)
        if unbalanced:
            i = max(text.rfind('"'), text.rfind("“"))
            _add(out, seen, text, "unbalanced_quote", "medium", max(i, 0), max(i, 0) + 1, "A quotation mark is opened and never closed.")
    except Exception:
        return out
    return out


def leaks(text: Optional[str], *, exempt=()) -> bool:
    """True when model output must not be shown as written (any `scan_generated` finding): the caller falls back to its deterministic text."""
    return bool(scan_generated(text, exempt=exempt))


def scan(text: Optional[str]) -> List[Finding]:
    """All findings for a brief's text, in document order (at most MAX_FINDINGS). Never raises; never edits `text`."""
    text = text or ""
    if not text.strip():
        return []
    out: List[Finding] = []
    seen: set = set()
    for scanner in (_artifacts, _nomenclature, _statutes):
        try:
            scanner(text, out, seen)
        except Exception:   # one scanner failing never blocks the others or the audit
            continue
    pos = {id(f): text.find(f["text"] or "") for f in out}
    out.sort(key=lambda f: (pos[id(f)] if pos[id(f)] >= 0 else 10 ** 9, f["kind"] or ""))
    return out[:MAX_FINDINGS]
