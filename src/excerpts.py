"""Turn a fetched judgment (HTML) into plain text and pick a claim-relevant excerpt for the verifier."""
import html
import math
import os
import re
from typing import List, Optional, Set

def _budget_from_env() -> int:
    try:
        return max(2_000, int(os.environ.get("CITESAFE_EXCERPT_CHARS", "")))
    except ValueError:
        return 8_000


# Characters handed to the LLM (~2.3k tokens). Groq's free tier allows only ~8k tokens per minute, so
# a smarter 8k excerpt beats a blind 12k one. Override with CITESAFE_EXCERPT_CHARS.
EXCERPT_BUDGET = _budget_from_env()
HEAD_SHARE, CONCLUSION_SHARE, TAIL_SHARE = 0.12, 0.25, 0.20  # the rest goes to claim-keyword passages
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
    """Distinctive claim words: 4+ letter words (stop-listed) and 2-5 letter acronyms such as FIR or UAPA."""
    words = re.findall(r"[A-Za-z]+", text or "")
    out = {w.lower() for w in words if len(w) >= 4 and w.lower() not in _STOP}
    out |= {w.lower() for w in words if w.isupper() and 2 <= len(w) <= 5}
    return out


def _words(text: str) -> Set[str]:
    return set(re.findall(r"[a-z]+", text.lower()))


# Phrases that mark the court stating its ratio or disposing of the matter.
_CUES = ("we hold", "it is held", "held that", "we conclude", "in conclusion", "in view of the above",
         "in view of the foregoing", "for the foregoing reasons", "for the reasons", "in the result",
         "accordingly", "disposed of", "we answer", "the reference is answered", "ratio", "we are of the view",
         "we are of the opinion", "must be held", "is mandatory", "is unconstitutional")
_BOILERPLATE = re.compile(r"^(equivalent citations?|author\b|bench\b|cites?\b|cited by\b|citing\b|"
                          r"\d+\s+docs?\b|judgment\b$|headnote\b)", re.I)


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


def _cue_score(para: str, late: bool) -> float:
    low = para.lower()
    hits = sum(1 for c in _CUES if c in low)
    return min(hits, 3) * (2.0 if late else 1.0)


def select_excerpt(text: str, claim: str, budget: Optional[int] = None) -> str:
    """Deterministic excerpt carrying the substantive reasoning, not just the procedural front matter.

    Built from: a short head (citation/bench boilerplate skipped), the tail (operative order), the
    paragraphs with concluding language ("we hold", "in view of the above", "disposed of", ...) with extra
    weight in the final 20% of the judgment, and the paragraphs sharing the claim's rarer keywords.
    Text within budget is returned unchanged. Every returned passage is a verbatim substring of `text`
    (joined with '[...]' markers), so quotes taken from the excerpt stay checkable.
    """
    budget = budget or EXCERPT_BUDGET
    text = (text or "").strip()
    if len(text) <= budget:
        return text
    paras = _chunks(text)
    n = len(paras)
    chosen: Set[int] = set()
    used = 0

    def take(i: int) -> None:
        nonlocal used
        chosen.add(i)
        used += len(paras[i]) + len(GAP)

    # 1. head, skipping citation-list / bench boilerplate and one-line fragments near the top
    head_budget, got = int(budget * HEAD_SHARE), 0
    for i in range(n):
        if got >= head_budget:
            break
        if i < 20 and (_BOILERPLATE.match(paras[i]) or len(paras[i]) < 40):
            continue
        take(i)
        got += len(paras[i]) + 1
    # 2. tail: the operative order (signature lines and other fragments skipped)
    tail_budget, got = int(budget * TAIL_SHARE), 0
    for i in range(n - 1, -1, -1):
        if got >= tail_budget or i in chosen:
            break
        if len(paras[i]) < 30:
            continue
        take(i)
        got += len(paras[i]) + 1
    # 3. concluding language, best first, later paragraphs winning ties
    late_from = int(n * 0.8)
    cues = sorted(((_cue_score(p, i >= late_from), i) for i, p in enumerate(paras) if i not in chosen),
                  key=lambda t: (-t[0], -t[1]))
    concl_budget, got = int(budget * CONCLUSION_SHARE), 0
    for score, i in cues:
        if score <= 0 or got >= concl_budget:
            break
        if used + len(paras[i]) + len(GAP) > budget:
            continue
        take(i)
        got += len(paras[i]) + len(GAP)
    # 4. paragraphs sharing the claim's keywords, rarer words weighing more
    claim_terms = _terms(claim)
    if claim_terms:
        para_words = [_words(p) for p in paras]
        weight = {t: math.log(1 + n / (1 + sum(1 for w in para_words if t in w))) for t in claim_terms}
        scored = sorted(
            ((sum(weight[t] for t in claim_terms if t in para_words[i]), i) for i in range(n) if i not in chosen),
            key=lambda t: (-t[0], t[1]))
        for score, i in scored:
            if score <= 0:
                break
            if used + len(paras[i]) + len(GAP) > budget:
                continue
            take(i)
    out, prev = [], None
    for i in sorted(chosen):
        if prev is not None and i != prev + 1:
            out.append(GAP.strip("\n"))
        out.append(paras[i])
        prev = i
    return "\n".join(out)


_FOCUS_STOP = frozenset("a an the of in on to for and or is are was were be been by with as at that this it its from which who whom "
                        "not no only any all such shall may can also has have had".split())


def _focus_words(s: str) -> set:
    return {w for w in re.findall(r"[a-z]+", (s or "").lower()) if w not in _FOCUS_STOP and len(w) > 2}


def focused_excerpt(text: str, claim: str, budget: int = 6000, top: int = 6) -> str:
    """The passages of the judgment that talk about what the claim says: the sentences sharing the most content words
    with it, plus their neighbours, in document order. A quoted rule is judged against THESE, not against a generic
    head/tail excerpt that may not contain the passage at all (which made the model guess). '' if nothing overlaps."""
    want = _focus_words(claim)
    sents = [re.sub(r"\s+", " ", s.strip()) for s in re.split(r"(?<=[.;!?])\s+|\n\s*\n", text or "") if len(s.split()) >= 6]
    if not want or not sents:
        return ""
    scored = sorted(((len(want & _focus_words(s)) / len(want), i) for i, s in enumerate(sents)), reverse=True)[:top]
    scored = [(sc, i) for sc, i in scored if sc >= 0.25]
    picked = sorted({j for _, i in scored for j in (i - 1, i, i + 1) if 0 <= j < len(sents)})
    out, used = [], 0
    for j in picked:
        if used + len(sents[j]) > budget:
            break
        out.append(sents[j])
        used += len(sents[j]) + 7
    return " [...] ".join(out)
