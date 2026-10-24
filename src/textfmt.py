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
