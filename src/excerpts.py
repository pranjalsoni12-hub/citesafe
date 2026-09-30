"""Turn a fetched judgment (HTML) into plain text and pick a claim-relevant excerpt for the verifier."""
import html
import re
from typing import List, Set

EXCERPT_BUDGET = 12_000  # characters handed to Gemini (~3k tokens)
HEAD_CHARS = 3_000       # bench, headnote, issues
TAIL_CHARS = 2_000       # conclusion / operative order
CHUNK_CHARS = 1_500      # long paragraphs are split so any part can be selected
GAP = "\n[...]\n"

_DROP_BLOCKS = re.compile(r"<(script|style)\b.*?</\1>", re.I | re.S)
_BREAKS = re.compile(r"</(p|div|blockquote|pre|li|tr|h[1-6])>|<br\s*/?>", re.I)
_TAGS = re.compile(r"<[^>]+>")
_STOP = {"that", "this", "with", "from", "have", "been", "were", "which", "their", "there", "held",
         "court", "case", "under", "into", "than", "then", "also", "such", "shall", "whether",
         "where", "when", "must", "only", "even", "will", "would", "could", "does", "not", "and",
         "the", "for", "are", "any", "all"}


def html_to_text(raw: str) -> str:
    text = _DROP_BLOCKS.sub(" ", raw or "")
    text = _BREAKS.sub("\n", text)
    text = html.unescape(_TAGS.sub("", text))
    lines = [" ".join(line.split()) for line in text.splitlines()]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()


def _terms(text: str) -> Set[str]:
    return {w for w in re.findall(r"[a-z]{4,}", (text or "").lower()) if w not in _STOP}


def _chunks(text: str) -> List[str]:
    out = []
    for para in (p.strip() for p in text.split("\n")):
        while len(para) > CHUNK_CHARS:
            cut = para.rfind(" ", 0, CHUNK_CHARS)
            cut = cut if cut > CHUNK_CHARS // 2 else CHUNK_CHARS
            out.append(para[:cut].strip())
            para = para[cut:].strip()
        if para:
            out.append(para)
    return out


def select_excerpt(text: str, claim: str, budget: int = EXCERPT_BUDGET) -> str:
    """Deterministic excerpt: head + tail + the passages sharing most keywords with the claim.

    Text within budget is returned unchanged. Every returned passage is a verbatim substring of `text`
    (passages are joined with '[...]' markers), so quotes taken from the excerpt stay checkable.
    """
    text = (text or "").strip()
    if len(text) <= budget:
        return text
    paras = _chunks(text)
    chosen: Set[int] = set()
    used = 0
    for i, p in enumerate(paras):  # head
        if used >= HEAD_CHARS:
            break
        chosen.add(i)
        used += len(p) + 1
    used_tail = 0
    for i in range(len(paras) - 1, -1, -1):  # tail
        if used_tail >= TAIL_CHARS or i in chosen:
            break
        chosen.add(i)
        used_tail += len(paras[i]) + 1
    used += used_tail
    claim_terms = _terms(claim)
    scored = sorted(
        ((len(claim_terms & _terms(p)), i) for i, p in enumerate(paras) if i not in chosen),
        key=lambda t: (-t[0], t[1]))
    for score, i in scored:
        if score == 0:
            break
        if used + len(paras[i]) + len(GAP) > budget:
            continue
        chosen.add(i)
        used += len(paras[i]) + len(GAP)
    out, prev = [], None
    for i in sorted(chosen):
        if prev is not None and i != prev + 1:
            out.append(GAP.strip("\n"))
        out.append(paras[i])
        prev = i
    return "\n".join(out)
