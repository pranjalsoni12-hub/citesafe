"""Text shaping shared by the pipeline, the PDF and the web payload: never cut a sentence mid-word, never print a literal '\\n'."""
import re
from typing import List

_SENTENCE = re.compile(r"(?<=[.!?])\s+(?=[\"'“‘(\[]?[A-Z0-9])")
_LITERAL_BREAK = re.compile(r"\\r\\n|\\n|\\r")


def clip_words(text: str, limit: int) -> str:
    """At most `limit` characters, cut at a word boundary with an ellipsis when anything was dropped."""
    t = " ".join((text or "").split())
    if len(t) <= limit:
        return t
    cut = t[:limit + 1].rsplit(" ", 1)[0] if " " in t[:limit + 1] else t[:limit]
    return cut.rstrip(" ,;:-–—") + "…"


def clip_sentence(text: str, limit: int) -> str:
    """The longest run of whole sentences within `limit` characters; a single over-long first sentence is clipped on a word."""
    t = " ".join((text or "").split())
    if len(t) <= limit:
        return t
    out = ""
    for s in _SENTENCE.split(t):
        if len(out) + len(s) + (1 if out else 0) > limit:
            break
        out = f"{out} {s}".strip()
    return out if out else clip_words(t, limit)


def unescape_breaks(text: str) -> str:
    """A model's JSON sometimes carries the two characters backslash-n instead of a line break: make them real breaks."""
    return _LITERAL_BREAK.sub("\n", text or "")


def paragraphs(text: str) -> List[str]:
    """The paragraphs of a block (blank-line separated), literal escapes turned into breaks, inner whitespace collapsed."""
    return [" ".join(p.split()) for p in re.split(r"\n\s*\n", unescape_breaks(text).strip()) if p.strip()]


_MONTHS = {m: i for i, m in enumerate(("january", "february", "march", "april", "may", "june", "july", "august", "september", "october",
                                       "november", "december"), start=1)}
_MONTH_RE = "|".join(list(_MONTHS) + ["jan", "feb", "mar", "apr", "jun", "jul", "aug", "sep", "sept", "oct", "nov", "dec"])
DATE_PATTERN = (r"\d{1,2}(?:st|nd|rd|th)?\s+(?:" + _MONTH_RE + r")\.?,?\s+\d{4}|(?:" + _MONTH_RE + r")\.?\s+\d{1,2}(?:st|nd|rd|th)?,?\s+\d{4}"
                r"|\d{1,2}[./-]\d{1,2}[./-]\d{4}")
_DMY = re.compile(r"\b(\d{1,2})(?:st|nd|rd|th)?\s+(" + _MONTH_RE + r")\.?,?\s+(\d{4})\b", re.I)
_MDY = re.compile(r"\b(" + _MONTH_RE + r")\.?\s+(\d{1,2})(?:st|nd|rd|th)?,?\s+(\d{4})\b", re.I)
_NUM = re.compile(r"\b(\d{1,2})[./-](\d{1,2})[./-](\d{4})\b")


def _month(name: str) -> int:
    n = name.lower().rstrip(".")
    return _MONTHS.get(n) or next(i for m, i in _MONTHS.items() if m.startswith(n[:3]))


def parse_date(text: str):
    """The first calendar date in `text`, in the forms Indian drafting uses (11.09.2009, 11 September, 2009, September 11, 2009), or None."""
    import datetime
    for rx, kind in ((_DMY, "dmy"), (_MDY, "mdy"), (_NUM, "num")):
        m = rx.search(text or "")
        if not m:
            continue
        try:
            if kind == "dmy":
                return datetime.date(int(m.group(3)), _month(m.group(2)), int(m.group(1)))
            if kind == "mdy":
                return datetime.date(int(m.group(3)), _month(m.group(1)), int(m.group(2)))
            return datetime.date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
        except (ValueError, StopIteration):
            continue
    return None
