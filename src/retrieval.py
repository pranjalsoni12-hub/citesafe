"""Targeted, in-memory retrieval of the part of a long judgment that bears on a claim (stdlib only, deterministic, no model).

A short judgment (<= the caller's threshold) is passed whole, so a short order keeps its full context. A long one is indexed into
paragraphs and only the paragraphs that carry the claim reach the model:

  * quoted words        -> `best_match` (word n-gram inverted index) isolates the exact paragraph;
  * stated / paraphrased -> BM25 over paragraphs with the claim's distinctive stems, statutory provisions (Article 16(4), Section 154) and
                           acronyms, plus a co-occurrence bonus; the top 1-3 confident paragraphs, each with its neighbouring sentence;
  * nothing confident   -> structural anchors: the operative conclusion (last 10-15 paragraphs) and the headnote / syllabus when present.

`corroborated()` is the evidence gate for Ratio Unconfirmed: a claim whose terms are found together in the judgment (or in its anchors) is
not 'unconfirmed'.
"""
import math
import os
import re
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence, Tuple

from src.diff_engine import best_match

CONFIDENT = 0.5            # share of the claim's (weighted) terms one paragraph must carry
MIN_TERMS_PRESENT = 2      # ... and at least this many distinct terms (fewer is a coincidence, not corroboration)
K1, B = 1.5, 0.75          # BM25
MAX_PARA_CHARS = 1_500
MIN_PARA_CHARS = 40
TOP_PARAS = 3
GAP = "\n[...]\n"
CONCLUSION_PARAS = (10, 15)
CONCLUSION_CHARS = 3_000
HEADNOTE_CHARS = 2_500


def window_words() -> int:
    try:
        return max(200, int(os.environ.get("CITESAFE_WINDOW_WORDS", "")))
    except ValueError:
        return 1_200


@dataclass
class Para:
    index: int
    start: int
    end: int
    text: str


@dataclass
class Context:
    text: str                       # what the model reads
    mode: str                       # full | quote | lexical | structural
    coverage: float = 0.0           # weighted share of the claim's terms in the best paragraph / the anchors
    corroborated: bool = False
    anchors_used: List[str] = field(default_factory=list)
    best: Optional[Tuple[int, int]] = None   # character span of the best paragraph in the judgment


# ---------- paragraph index ----------

_SENT_SPLIT = re.compile(r"(?<=[.;?!])\s+")


def paragraphs(text: str) -> List[Para]:
    """Lines / numbered blocks of the judgment; fragments under 40 characters join the next block, blocks over 1,500 split at sentence ends."""
    raw: List[Tuple[int, int]] = []
    for m in re.finditer(r"[^\n]+", text):
        s, e = m.start(), m.end()
        while s < e and text[s].isspace():
            s += 1
        while e > s and text[e - 1].isspace():
            e -= 1
        if e > s:
            raw.append((s, e))
    merged: List[Tuple[int, int]] = []
    carry: Optional[int] = None
    for s, e in raw:
        if carry is not None:
            s, carry = carry, None
        if e - s < MIN_PARA_CHARS and (s, e) != raw[-1]:
            carry = s
            continue
        merged.append((s, e))
    out: List[Para] = []
    for s, e in merged:
        if e - s <= MAX_PARA_CHARS:
            out.append(Para(len(out), s, e, text[s:e]))
            continue
        pos, buf_start = s, s
        for sent in _SENT_SPLIT.split(text[s:e]):
            at = text.find(sent, pos, e)
            at = pos if at < 0 else at
            if at + len(sent) - buf_start > MAX_PARA_CHARS and at > buf_start:
                out.append(Para(len(out), buf_start, at, text[buf_start:at].strip()))
                buf_start = at
            pos = at + len(sent)
        if e > buf_start:
            out.append(Para(len(out), buf_start, e, text[buf_start:e].strip()))
    return out


# ---------- terms ----------

_PROVISION = re.compile(r"\b(article|art|section|sec|s|order|rule|r|clause|para|paragraph)\.?\s*([ivxlc]+|\d+[a-z]?)\s*((?:\(\s*\w+\s*\)\s*)*)", re.I)
_PROV_KIND = {"article": "art", "art": "art", "section": "sec", "sec": "sec", "s": "sec", "order": "ord", "rule": "rule", "r": "rule",
              "clause": "cl", "para": "para", "paragraph": "para"}
_ACRONYM = re.compile(r"\b[A-Z]{2,5}\b")
_TOKEN = re.compile(r"[a-z]{4,}")


def provisions(text: str) -> List[str]:
    """'Article 16(4)' -> 'art16_4', 'Section 154' -> 'sec154': one token per statutory provision, spelling-insensitive."""
    out = []
    for kind, num, subs in _PROVISION.findall(text or ""):
        if kind.lower() in ("s", "r", "para") and not (num.isdigit() or subs):
            continue   # 'r v' / 's i' are not provisions
        subs = "_".join(re.findall(r"\w+", subs.lower()))
        out.append(f"{_PROV_KIND[kind.lower()]}{num.lower()}" + (f"_{subs}" if subs else ""))
    return out


def tokens_of(text: str) -> List[str]:
    """What a paragraph is indexed by: 6-letter stems of its 4+ letter words, its provisions and its acronyms."""
    low = (text or "").lower()
    return [w[:6] for w in _TOKEN.findall(low)] + provisions(text) + [a.lower() for a in _ACRONYM.findall(text or "")]


def query_terms(claim: str, subject_terms: Optional[Sequence[str]] = None) -> Dict[str, float]:
    """The claim's weighted terms: distinctive stems 1.0, acronyms 1.5, statutory provisions 2.0."""
    if subject_terms is None:
        from src.verifier import distinctive_terms   # lazy: verifier imports this module
        subject_terms = distinctive_terms(claim)
    terms: Dict[str, float] = {w[:6]: 1.0 for w in subject_terms}
    for a in _ACRONYM.findall(claim or ""):
        terms.setdefault(a.lower(), 1.5)
    for p in provisions(claim):
        terms[p] = 2.0
    return terms


# ---------- ranking ----------

def bm25_rank(paras: Sequence[Para], terms: Dict[str, float]) -> List[Tuple[float, float, int]]:
    """[(score, coverage, paragraph index)] best first. `coverage` = weighted share of the query terms present in the paragraph; the BM25
    score is scaled by (0.5 + coverage) so a paragraph carrying the terms TOGETHER beats one repeating a single term."""
    if not paras or not terms:
        return []
    docs = [tokens_of(p.text) for p in paras]
    n = len(docs)
    avg = (sum(len(d) for d in docs) / n) or 1.0
    df = {t: sum(1 for d in docs if t in set(d)) for t in terms}
    total_w = sum(terms.values())
    ranked = []
    for i, d in enumerate(docs):
        tf: Dict[str, int] = {}
        for tok in d:
            if tok in terms:
                tf[tok] = tf.get(tok, 0) + 1
        if not tf:
            continue
        score = 0.0
        for t, f in tf.items():
            idf = math.log(1 + (n - df[t] + 0.5) / (df[t] + 0.5))
            score += terms[t] * idf * f * (K1 + 1) / (f + K1 * (1 - B + B * len(d) / avg))
        coverage = sum(terms[t] for t in tf) / total_w
        ranked.append((round(score * (0.5 + coverage), 6), round(coverage, 4), i))
    ranked.sort(key=lambda r: (-r[0], r[2]))
    return ranked


def _confident(coverage: float, present: int, terms: Dict[str, float]) -> bool:
    return coverage >= CONFIDENT and present >= min(MIN_TERMS_PRESENT, len(terms))


def _present(text: str, terms: Dict[str, float]) -> Tuple[float, int]:
    have = set(tokens_of(text)) & set(terms)
    return (sum(terms[t] for t in have) / sum(terms.values())) if terms else 0.0, len(have)


def _last_sentence(s: str) -> str:
    parts = [p for p in _SENT_SPLIT.split(s.strip()) if p]
    return parts[-1] if parts else ""


def _first_sentence(s: str) -> str:
    parts = [p for p in _SENT_SPLIT.split(s.strip()) if p]
    return parts[0] if parts else ""


def _windowed(paras: Sequence[Para], picked: Sequence[int], cap_words: int) -> str:
    """The chosen paragraphs (`picked` is best first) in document order, each with the sentence before and after it; the weakest are dropped
    until the text fits the word cap."""
    ranked = list(dict.fromkeys(picked))
    while True:
        chosen = sorted(ranked)
        pieces: List[Tuple[int, str]] = []
        for i in chosen:
            before = _last_sentence(paras[i - 1].text) if i > 0 and (i - 1) not in chosen else ""
            after = _first_sentence(paras[i + 1].text) if i + 1 < len(paras) and (i + 1) not in chosen else ""
            pieces.append((i, " ".join(x for x in (before, paras[i].text, after) if x)))
        if sum(len(t.split()) for _, t in pieces) <= cap_words or len(ranked) == 1:
            break
        ranked.pop()
    out, prev = [], None
    for i, t in pieces:
        if prev is not None and i != prev + 1:
            out.append(GAP.strip("\n"))
        out.append(t)
        prev = i
    return "\n".join(out)


# ---------- structural anchors ----------

_NUMBERED = re.compile(r"^(?:\(\d{1,4}\)|\d{1,4}[.)])\s")
_HEADNOTE = re.compile(r"^\s*(head\s*-?\s*note|syllabus|summary)\b", re.I)


def structural_anchors(paras: Sequence[Para]) -> List[Tuple[str, str]]:
    """[(name, text)]: the headnote / syllabus (when the text has one near the top) and the operative conclusion (the last 10-15 paragraphs)."""
    out: List[Tuple[str, str]] = []
    top = paras[: max(30, len(paras) // 3)]
    for p in top:
        if _HEADNOTE.match(p.text):
            used, body = 0, []
            for k, q in enumerate(paras[p.index: p.index + 25]):
                if used + len(q.text) > HEADNOTE_CHARS or (k and _NUMBERED.match(q.text)):   # the headnote ends where the numbered text begins
                    break
                body.append(q.text)
                used += len(q.text)
            if body:
                out.append(("headnote", "\n".join(body)))
            break
    tail, used = [], 0
    for q in reversed(paras):
        if len(q.text) < 30:
            continue
        if (len(tail) >= CONCLUSION_PARAS[1]) or (len(tail) >= CONCLUSION_PARAS[0] and used + len(q.text) > CONCLUSION_CHARS):
            break
        tail.append(q.text)
        used += len(q.text)
    if tail:
        out.append(("conclusion", "\n".join(reversed(tail))))
    return out


# ---------- quotes ----------

def quote_paragraphs(paras: Sequence[Para], text: str, spans: Sequence[str]) -> Tuple[List[int], float]:
    """Paragraph indexes holding the best match of each quoted span (word n-gram index), and the lowest similarity found."""
    picked, lowest = [], 1.0
    for span in spans:
        m = best_match(span, text)
        if m is None:
            lowest = 0.0
            continue
        lowest = min(lowest, m.ratio)
        for p in paras:
            if p.start <= m.start < p.end or p.start < m.end <= p.end:
                picked.append(p.index)
    return picked, lowest


# ---------- the public entry points ----------

def build_context(text: str, claim: str, spans: Optional[Sequence[str]] = None, *, threshold: int = 15_000,
                  terms: Optional[Sequence[str]] = None) -> Context:
    """What the model should read about `claim` in `text`: the whole text when it is no longer than `threshold`, else the targeted window."""
    text = (text or "").strip()
    spans = [s for s in (spans or []) if s]
    q = query_terms(" ".join(spans) if spans else claim, terms)
    if len(text) <= threshold:   # short judgment: nothing is sliced, so nothing can be missed
        c = _corroboration(text, q)
        return Context(text, "full", c.coverage, c.corroborated, [], c.best)
    paras = paragraphs(text)
    cap = window_words()
    if spans:
        picked, lowest = quote_paragraphs(paras, text, spans)
        if picked and lowest >= 0.3:
            return Context(_windowed(paras, picked, cap), "quote", 1.0, True, [], (paras[picked[0]].start, paras[picked[0]].end))
    ranked = bm25_rank(paras, q)
    good = [(s, c, i) for s, c, i in ranked if _confident(c, _present(paras[i].text, q)[1], q)][:TOP_PARAS]
    if good:
        return Context(_windowed(paras, [i for _, _, i in good], cap), "lexical", good[0][1], True, [],
                       (paras[good[0][2]].start, paras[good[0][2]].end))
    anchors = structural_anchors(paras)
    body = "\n[...]\n".join(t for _, t in anchors)
    cov, present = _present(body, q)
    return Context(body, "structural", cov, _confident(cov, present, q), [n for n, _ in anchors],
                   None)


def _corroboration(text: str, q: Dict[str, float]) -> Context:
    """Is the claim's subject in the judgment? A confident paragraph, else its headnote / conclusion."""
    paras = paragraphs(text)
    ranked = bm25_rank(paras, q)
    for _, c, i in ranked:
        if _confident(c, _present(paras[i].text, q)[1], q):
            return Context(text, "full", c, True, [], (paras[i].start, paras[i].end))
    anchors = structural_anchors(paras)
    cov, present = _present("\n".join(t for _, t in anchors), q)
    best = ranked[0][1] if ranked else 0.0
    return Context(text, "full", max(best, cov), _confident(cov, present, q), [n for n, _ in anchors])


def corroborated(text: str, claim: str, threshold: int = 15_000, terms: Optional[Sequence[str]] = None) -> bool:
    """True when the judgment itself carries the claim's terms together (a confident paragraph, or its headnote / conclusion)."""
    text = (text or "").strip()
    q = query_terms(claim, terms)
    if not q or not text:
        return False
    if len(text) <= threshold:
        return _corroboration(text, q).corroborated
    return build_context(text, claim, None, threshold=threshold, terms=terms).corroborated
