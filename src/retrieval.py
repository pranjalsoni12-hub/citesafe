"""Targeted, in-memory retrieval of the part of a long judgment that bears on a claim (stdlib only, deterministic, no model).

A short judgment (<= the caller's threshold) is passed whole, so a short order keeps its full context. A long one is indexed into
paragraphs and only the paragraphs that carry the claim reach the model:

  * quoted words        -> `best_match` (word n-gram inverted index) isolates the exact paragraph;
  * stated / paraphrased -> BM25 over paragraphs with the claim's distinctive stems, statutory provisions (Article 16(4), Section 154) and
                           acronyms, plus a co-occurrence bonus; the top 1-3 confident paragraphs, each with its neighbouring sentence;
  * rule signalling     -> paragraphs where the bench formulates, affirms or applies a rule (five families of patterns) outrank recitation of
                           the record and one-line decrees;
  * nothing confident   -> structural anchors: the operative conclusion (last 10-15 paragraphs) and the headnote / syllabus when present.

`corroborated()` is the evidence gate for Ratio Unconfirmed: a claim whose terms are found together in the judgment (or in its anchors) is
not 'unconfirmed'.
"""
import math
import os
import re
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence, Tuple

from src.diff_engine import MAX_SNIPPET_CHARS, anchor_of, best_match, extract_passage, sentence_spans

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


_NUMBERED_START = re.compile(r"^\(?\d{1,3}[.)]\s+\S")
_PAGE_NO = re.compile(r"^(?:page\s+)?\d{1,4}$", re.I)
WRAP_LINE_CHARS = 110      # a judgment whose typical line is shorter than this is hard-wrapped (a line is not a paragraph)
WRAP_UNFINISHED = 0.55     # ... and most of its lines stop without sentence punctuation
GROUP_MIN_CHARS = 250


def _is_hard_wrapped(raw: Sequence[Tuple[int, int]], text: str) -> bool:
    if len(raw) < 12:
        return False
    lens = sorted(e - s for s, e in raw)
    unfinished = sum(1 for s, e in raw if text[e - 1] not in '.;:?!"\u201d\u2019)')
    return lens[len(lens) // 2] < WRAP_LINE_CHARS and unfinished / len(raw) >= WRAP_UNFINISHED


def _logical_paragraphs(raw: Sequence[Tuple[int, int]], text: str) -> List[Tuple[int, int]]:
    """Hard-wrapped text (some judgments put a blank line after EVERY printed line): the lines of one paragraph are joined again. A new
    paragraph starts at a numbered marker ('27. ...'), or at a capital after a sentence end once the buffer is long enough; page numbers are dropped."""
    out: List[Tuple[int, int]] = []
    cur: Optional[List[int]] = None
    for s, e in raw:
        line = text[s:e]
        if _PAGE_NO.match(line):
            continue
        starts = bool(_NUMBERED_START.match(line))
        if cur is not None and not starts and (cur[1] - cur[0]) >= GROUP_MIN_CHARS and text[cur[1] - 1] in ".?!\u201d\"" and line[:1].isupper():
            starts = True
        if cur is None or starts:
            if cur is not None:
                out.append((cur[0], cur[1]))
            cur = [s, e]
        else:
            cur[1] = e
    if cur is not None:
        out.append((cur[0], cur[1]))
    return out


def paragraphs(text: str) -> List[Para]:
    """Lines / numbered blocks of the judgment (hard-wrapped text is joined back into its paragraphs); fragments under 40 characters join the next
    block, blocks over 1,500 split at sentence ends."""
    raw: List[Tuple[int, int]] = []
    for m in re.finditer(r"[^\n]+", text):
        s, e = m.start(), m.end()
        while s < e and text[s].isspace():
            s += 1
        while e > s and text[e - 1].isspace():
            e -= 1
        if e > s:
            raw.append((s, e))
    if _is_hard_wrapped(raw, text):
        raw = _logical_paragraphs(raw, text)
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


# ---------- judicial signalling: where a bench formulates a rule ----------
# Broad FAMILIES of patterns (flexible morphology, optional adverbs and determiners), not a phrase list: the court's rule is whatever the bench
# formulates, affirms or applies in these ways. They steer which paragraphs the model reads; the model and the rubric still decide the verdict.

_I = re.IGNORECASE
_FAMILIES: Dict[str, List["re.Pattern[str]"]] = {
    "bench_opinion": [   # the bench speaks as 'we' / 'in our ...' and states a view, a holding or a conclusion
        re.compile(r"\b(?:we|this\s+court|the\s+bench)\b[^.;]{0,80}\b(?:hold|held|declare|conclude|rule|find(?!\s+no\b)|opine|are\s+of\s+the\b[^.;]{0,30}\b(?:view|opinion)|"
                   r"are\s+(?:\w+ly\s+)?of\s+(?:the\s+)?(?:\w+\s+){0,2}(?:view|opinion))\b", _I),
        re.compile(r"\bin\s+our\s+(?:\w+\s+){0,2}(?:view|opinion|judg(?:e)?ment|understanding)\b", _I),
        re.compile(r"\b(?:no|not\s+the\s+(?:slightest|least))\s+hesitation\s+in\s+\w+ing\b|\bunhesitatingly\b", _I),
        re.compile(r"\b(?:inescapable|inevitable)\b|\bnecessarily\s+follows\b|\bonly\s+conclusion\b", _I),
    ],
    "settled_law": [   # established or emerging jurisprudence
        re.compile(r"\b(?:well|long|firmly|now)[-\s]*(?:settled|established|entrenched|recognised|recognized)\b|\bsettled\s+(?:proposition|position|principle|law)\b", _I),
        re.compile(r"\bno\s+longer\s+res\s+integra\b|\bres\s+integra\b", _I),
        re.compile(r"\b(?:legal\s+)?position\s+(?:that\s+)?emerg\w+|\bconspectus\b|\bsurvey\s+of\s+(?:the\s+)?(?:\w+\s+)?(?:precedents?|authorities|decisions|case\s+law)\b", _I),
        re.compile(r"\bprinciples?\s+(?:governing|applicable|that\s+emerge|which\s+emerge|laid\s+down|culled)\b|\bbroadly\s+stated\b|\bcatena\s+of\s+(?:decisions|judg)", _I),
    ],
    "rule_framing": [   # questions for consideration, answers, guidelines and multi-part tests
        re.compile(r"\bquestions?\s+(?:that\s+|which\s+)?(?:arises?|for\s+(?:our\s+)?consideration|framed|to\s+be\s+decided)\b", _I),
        re.compile(r"\bour\s+(?:answer|conclusion|finding)s?\s+to\s+(?:the\s+)?(?:question|issue|point)\b", _I),
        re.compile(r"\b(?:guidelines?|tests?|conditions?|principles?)\b[^.]{0,60}\b(?:are|is|as\s+follows|laid\s+down|enumerated)\b[^.]{0,30}(?::|\(\s*(?:i|a|1)\s*\))", _I),
    ],
    "submission": [   # the bench adopts or rejects a party's legal contention
        re.compile(r"\b(?:cannot|can\s+not|unable\s+to|not\s+able\s+to)\s+(?:accept|countenance|agree|subscribe|sustain|uphold)\b", _I),
        re.compile(r"\b(?:contention|submission|argument|plea)s?\b[^.;]{0,100}\b(?:cannot\s+be\s+(?:accepted|countenanced|sustained)|is\s+(?:misconceived|untenable|devoid\s+of\s+merit|without\s+merit)|merits?\s+acceptance|must\s+fail)\b", _I),
        re.compile(r"\b(?:fell|erred|committed\s+an?\s+error|was\s+wrong)\b[^.;]{0,50}\b(?:in\s+(?:holding|law|interpreting|construing|concluding)|by\s+holding)\b", _I),
    ],
    "statutory": [   # the scope of a provision, or the boundary between statute and contract
        re.compile(r"\b(?:section|sections|article|rule|clause)\s*\d+[a-z]?(?:\(\w+\))*[^.]{0,140}\b(?:mandate[sd]?|operates?|bars?|barred|does\s+not\s+(?:apply|bar|preclude)|"
                   r"scope|ambit|interpret\w*|constru\w+|attracted|applicable)\b", _I),
        re.compile(r"\b(?:scope|ambit|purview|meaning|interpretation|construction|applicability)\s+of\s+(?:section|sections|article|rule|clause)s?\s*\d+|"
                   r"\bact,?\s+(?:of\s+)?(?:1[89]|20)\d{2}\b|\boperates?\s+as\s+(?:an?\s+)?(?:absolute\s+)?bar\b|\bstatut(?:e|ory)\s+(?:bar|mandate|scheme|provision)\b", _I),
    ],
}
_DECREE = re.compile(r"^\W*(?:the\s+)?(?:(?:civil\s+|writ\s+|criminal\s+)?(?:appeals?|petitions?|applications?|suits?)\b[^.]{0,40}\b(?:dismissed|allowed|disposed)|"
                     r"ordered\s+accordingly|impugned\s+(?:judg(?:e)?ment|order)\s+(?:is\s+)?(?:upheld|affirmed|set\s+aside)|no\s+order\s+as\s+to\s+costs|"
                     r"parties\s+(?:shall|to)\s+bear)", _I)
DECREE_MAX_CHARS = 200
_PROCEEDING = (r"(?:special\s+leave\s+petitions?|slp|(?:civil\s+|criminal\s+|writ\s+|arbitration\s+|review\s+|revision\s+|transfer\s+|contempt\s+)?"
               r"(?:appeals?|petitions?|applications?|suits?|revisions?|references?|rule|matters?)|section\s+\d+[a-z]?\s+\w+(?:\s+\w+)?)")
_OUTCOME = (r"(?:dismiss\w+|allow\w+|reject\w+|disposed\s+of|discharged|made\s+absolute|withdrawn|decreed|partly\s+allowed|stands?\s+(?:dismissed|allowed|disposed)|"
            r"fails?|succeeds?)")
_DISPOSITION = re.compile(
    rf"(?:\b{_PROCEEDING}\b[^.;]{{0,70}}\b{_OUTCOME}\b)|"                                     # 'The SLP is dismissed (as withdrawn)', 'Criminal Appeal stands allowed'
    r"(?:\bno\s+(?:ground|grounds|reason|case|merit|force)\b[^.;]{0,40}\b(?:interfer\w+|appeal|petition)\b)|"   # 'no ground to interfere', 'no merit in the appeal'
    r"(?:\b(?:does|do)\s+not\s+warrant\s+(?:any\s+)?interference\b)|"
    r"(?:\b(?:ordered\s+accordingly|so\s+ordered|no\s+order\s+as\s+to\s+costs|(?:costs?|expenses)\s+(?:shall|to)\s+(?:follow|be\s+borne)|"
    r"(?:pending|interlocutory)\s+applications?[^.]{0,30}(?:disposed|stand))\b)|"
    r"(?:\bimpugned\s+(?:judg(?:e)?ment|order|decree)\b[^.;]{0,30}\b(?:upheld|affirmed|set\s+aside|quashed|confirmed|sustained)\b)|"
    r"(?:\b(?:decree|order|judg(?:e)?ment)\s+(?:is\s+)?(?:upheld|affirmed|confirmed|sustained)\b)", _I)
DISPOSITION_MAX_CHARS = 300


def principle_signals(paragraph: str) -> List[str]:
    """The signalling families a paragraph shows (empty for bare facts and mechanical decrees)."""
    text = paragraph or ""
    if is_decree(text):
        return []
    return [name for name, pats in _FAMILIES.items() if any(p.search(text) for p in pats)]


def is_disposition(paragraph: str) -> bool:
    """A short sentence that only records how the dispute ended ('The SLP is dismissed', 'Criminal Appeal stands allowed', 'Rule is discharged', 'no ground to
    interfere'). The outcome is never evidence about a rule, so it neither ranks, nor corroborates, nor supports an accusation. A paragraph that carries
    ratio-signalling wording is NEVER a disposition, however it ends."""
    t = (paragraph or "").strip()
    if not t or len(t) > DISPOSITION_MAX_CHARS or any(p.search(t) for pats in _FAMILIES.values() for p in pats):
        return False
    return bool(_DISPOSITION.search(t)) or is_decree(t)


def is_decree(paragraph: str) -> bool:
    """A one-line mechanical order ('Appeal dismissed', 'Ordered accordingly'): never the court's rule."""
    t = (paragraph or "").strip()
    return len(t) <= DECREE_MAX_CHARS and bool(_DECREE.search(t))


FACTS_SHARE = 0.15      # the opening recitation of the record is where factual narrative is looked for
_NARRATIVE = re.compile(
    r"\b(?:brief\s+facts?|facts\s+(?:of\s+the\s+case\s+)?(?:are|in\s+brief)|heard\s+(?:the\s+)?learned|was\s+(?:appointed|employed|posted|arrested|charged|"
    r"incorporated|registered|born|married)|(?:filed|preferred|instituted|lodged)\s+(?:a|an|the)\s+(?:writ\s+|civil\s+|criminal\s+)?(?:petition|suit|appeal|"
    r"complaint|application|reply|written\s+statement)|being\s+aggrieved|aggrieved\s+by|leave\s+granted|delay\s+condoned|dated\s+\d{1,2}[./-]\d{1,2}[./-]\d{2,4}|"
    r"on\s+\d{1,2}(?:st|nd|rd|th)?\s+(?:of\s+)?(?:january|february|march|april|may|june|july|august|september|october|november|december),?\s+\d{4})", _I)


def is_factual_narrative(paragraph: str) -> bool:
    """Explicit recital of the record (dates, appointments, filings, appearances) with no rule formulated in it."""
    t = paragraph or ""
    return bool(_NARRATIVE.search(t)) and not principle_signals(t)


# ---------- ranking ----------

def bm25_rank(paras: Sequence[Para], terms: Dict[str, float], *, signals: bool = True) -> List[Tuple[float, float, int]]:
    """[(score, coverage, paragraph index)] best first. `coverage` = weighted share of the query terms present in the paragraph; the BM25
    score is scaled by (0.5 + coverage) so a paragraph carrying the terms TOGETHER beats one repeating a single term. With `signals` the bench
    formulating a rule is boosted and an OPENING paragraph that is explicit factual narrative is skipped (nothing is dropped by position alone);
    `signals=False` is the plain BM25 ranking used as the fallback."""
    if not paras or not terms:
        return []
    docs = [tokens_of(p.text) for p in paras]
    n = len(docs)
    avg = (sum(len(d) for d in docs) / n) or 1.0
    df = {t: sum(1 for d in docs if t in set(d)) for t in terms}
    total_w = sum(terms.values())
    ranked = []
    lead = int(n * FACTS_SHARE)
    for i, d in enumerate(docs):
        if is_disposition(paras[i].text):
            continue                                                  # an outcome sentence is not evidence about a rule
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
        boost = 1.0
        if signals:
            if i < lead and is_factual_narrative(paras[i].text):
                continue                                               # an opening recital of the record, by what it says, not by where it sits
            boost = 1 + 0.2 * min(len(principle_signals(paras[i].text)), 3)   # the bench formulating a rule outranks recitation of the same words
        ranked.append((round(score * (0.5 + coverage) * boost, 6), round(coverage, 4), i))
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
    good = _confident_paras(paras, q)
    if good:
        return Context(_windowed(paras, [i for _, _, i in good], cap), "lexical", good[0][1], True, [],
                       (paras[good[0][2]].start, paras[good[0][2]].end))
    anchors = structural_anchors(paras)
    body = "\n[...]\n".join(t for _, t in anchors)
    cov, present = _present(body, q)
    # the best-ranked paragraph always goes in too: it is the 'closest passage' the card shows, and the model must have read it
    # (QA 2026-10-21: Associate Builders' rule was the closest passage, yet the headnote / conclusion window omitted it)
    near = closest_passage(text, claim if not spans else " ".join(spans))
    if near and near.get("snippet") and near["snippet"] not in body:
        body = f"{near['snippet']}\n[...]\n{body}"
    return Context(body, "structural", cov, _confident(cov, present, q), [n for n, _ in anchors],
                   None)


def _confident_paras(paras: Sequence[Para], q: Dict[str, float]) -> List[Tuple[float, float, int]]:
    """The top confident paragraphs: from the signal-boosted ranking, and, when that pool has none, from the plain BM25 ranking, so a rule stated
    without any signalling wording (or hidden behind a decoy that merely signals) is still found."""
    for signals in (True, False):
        good = [(s, c, i) for s, c, i in bm25_rank(paras, q, signals=signals) if _confident(c, _present(paras[i].text, q)[1], q)][:TOP_PARAS]
        if good:
            return good
    return []


def _corroboration(text: str, q: Dict[str, float]) -> Context:
    """Is the claim's subject in the judgment? A confident paragraph, else its headnote / conclusion."""
    paras = paragraphs(text)
    ranked = bm25_rank(paras, q)
    good = _confident_paras(paras, q)
    if good:
        _, c, i = good[0]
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


def closest_passage(text: str, claim: str) -> Optional[Dict[str, object]]:
    """The passage of the judgment nearest to the claim at ANY coverage: {'snippet', 'anchor', 'coverage'}, or None when nothing shares a term with it.
    The nearest paragraph is narrowed to the whole sentences that carry the claim's terms (the best sentence, grown to its neighbours while it fits), so
    the passage opens and closes on sentence boundaries instead of at the paragraph's first words or an arbitrary character."""
    text = (text or "").strip()
    q = query_terms(claim)
    if not text or not q:
        return None
    paras = paragraphs(text)
    ranked = bm25_rank(paras, q)
    if not ranked:
        return None
    _, cov, i = ranked[0]
    return {**_narrowed(text, paras[i], q), "coverage": cov}


def _narrowed(text: str, p: Para, q: Dict[str, float]) -> Dict[str, object]:
    """The whole sentences of paragraph `p` that carry the query's terms (the best sentence grown to its neighbours while it fits):
    {'snippet', 'anchor', 'start'}, opening and closing on sentence boundaries."""
    spans = sentence_spans(text[p.start:p.end])
    start, end = p.start, p.end
    if len(spans) > 1:
        score = [_present(text[p.start + a:p.start + b], q)[0] for a, b in spans]
        k = max(range(len(spans)), key=lambda j: (score[j], -j))
        lo = hi = k
        while True:   # grow to the following, then the preceding, sentence while the whole stays within the limit
            grew = False
            if hi + 1 < len(spans) and spans[hi + 1][1] - spans[lo][0] <= MAX_SNIPPET_CHARS:
                hi, grew = hi + 1, True
            if lo > 0 and spans[hi][1] - spans[lo - 1][0] <= MAX_SNIPPET_CHARS:
                lo, grew = lo - 1, True
            if not grew:
                break
        start, end = p.start + spans[lo][0], p.start + spans[hi][1]
    return {"snippet": extract_passage(text, start, end), "anchor": anchor_of(text, start), "start": start}


# ---------- who is speaking: the bench, or a party? ----------
_COUNSEL = re.compile(
    r"\b(?:learned\s+)?(?:senior\s+|junior\s+|standing\s+)?(?:counsel|advocate|attorney)s?\b|\b(?:mr|ms|mrs|dr|shri|smt)\.?\s+[A-Z]|"
    r"\b(?:the\s+)?(?:appellants?|respondents?|petitioners?|applicants?|plaintiffs?|defendants?|assessees?|revenue|state|union|employer|claimants?|insurer)\b"
    r"[^.;]{0,40}\b(?:contend\w*|submit\w*|argu\w*|urg\w*|plead\w*|aver\w*|assert\w*|canvass\w*|pressed|relied)\b|"
    r"\bit\s+(?:was|is|has\s+been)\s+(?:contended|submitted|argued|urged|pleaded|canvassed)\b|"
    r"\baccording\s+to\s+(?:the\s+)?(?:appellant|respondent|petitioner|applicant|assessee|revenue|state|insurer)s?\b|"
    r"\b(?:the\s+)?(?:contention|submission|argument)s?\s+(?:of|raised|advanced|put\s+forth|made)\b", _I)
_REJECT = re.compile(
    r"\b(?:cannot|can\s+not|unable\s+to)\s+(?:be\s+)?(?:accept\w*|countenanc\w*|sustain\w*|uphold\w*|agree\w*)|\bnot\s+(?:acceptable|tenable|sustainable|applicable|attracted)\b|"
    r"\b(?:without|devoid\s+of|no)\s+merit\b|\bmisconceived\b|\bmisplaced\b|\buntenable\b|\bdistinguish\w*|\b(?:has|have)\s+no\s+application\b|"
    r"\bdoes\s+not\s+apply\b|\brejected?\b|\bnot\s+good\s+law\b", _I)
_AGREE = re.compile(
    r"\bwe\s+(?:are\s+inclined\s+to\s+)?(?:agree|accept)\b|\brightly\s+(?:submitted|contended|argued|pointed)|\bforce\s+in\s+(?:the|this|that)\b|"
    r"\b(?:submission|contention|argument)s?\s+(?:is\s+|are\s+)?(?:well[-\s]?founded|correct|sound|acceptable|accepted)\b|\bwe\s+find\s+(?:merit|substance|force)\b", _I)
_BENCH_FAMILIES = ("bench_opinion", "settled_law", "rule_framing")


def attribution(paragraph: str, following: Sequence[str] = ()) -> str:
    """Whose words a claim-bearing paragraph is: 'COUNSEL' (a party's or counsel's submission the bench did not adopt), 'REJECTED' (the bench noted the
    point and rejected or distinguished it), else 'ADOPTED' (the bench's own reasoning, ratio or obiter, or neutral analysis). A submission the bench
    accepts in the next few paragraphs ('we agree', 'rightly submitted') is ADOPTED. Generic: no case, party or branch of law is named."""
    t = paragraph or ""
    signals = principle_signals(t)
    bench = any(f in signals for f in _BENCH_FAMILIES) or bool(_AGREE.search(t))
    if _COUNSEL.search(t) and not bench:
        return "ADOPTED" if any(_AGREE.search(f) for f in following[:3]) else "COUNSEL"
    if _REJECT.search(t) and not bench:
        return "REJECTED"
    return "ADOPTED"


def principle_evidence(text: str, claim: str) -> Dict[str, Optional[Dict[str, object]]]:
    """Over the WHOLE judgment (ratio or obiter, any paragraph), the best claim-bearing passage of each kind: {'ADOPTED', 'COUNSEL', 'REJECTED'}, each
    {'snippet', 'anchor', 'start', 'para', 'coverage'} or None. 'Confident' = the paragraph carries the claim's terms together (`_confident`)."""
    out: Dict[str, Optional[Dict[str, object]]] = {"ADOPTED": None, "COUNSEL": None, "REJECTED": None}
    text = (text or "").strip()
    q = query_terms(claim)
    if not text or not q:
        return out
    paras = paragraphs(text)
    for _, cov, i in bm25_rank(paras, q, signals=False)[:12]:
        if not _confident(cov, _present(paras[i].text, q)[1], q):
            continue
        kind = attribution(paras[i].text, [p.text for p in paras[i + 1:i + 4]])
        if out[kind] is None:
            out[kind] = {**_narrowed(text, paras[i], q), "para": i, "coverage": cov}
    return out


def is_complete_sentence(text: str) -> bool:
    """A whole sentence, fit to be shown to counsel as a pinpoint: opens on a capital, a digit or a quote (a leading paragraph number is
    fine), ends on sentence punctuation, and has at least 8 words. A clause cut out of a longer sentence is not."""
    t = re.sub(r"^\s*(?:\(\d{1,4}\)|\d{1,4}[.)])\s+", "", (text or "").strip())
    t = t.replace("[...]", "").strip()
    return bool(t) and len(t.split()) >= 8 and (t[0].isupper() or t[0].isdigit() or t[0] in "\"'“‘(") and t[-1] in ".?!\"”'’;" and t.rstrip("\"”'’")[-1:] in ".?!;"


def best_paragraph(text: str, claim: str) -> Optional[Dict[str, object]]:
    """The paragraph of the judgment most similar to the claim by TF-IDF cosine over the judgment's own paragraphs (stems, provisions, acronyms):
    {'similarity' 0..1, 'snippet', 'anchor', 'start'}, or None. One-line dispositions and the opening recital of the record never qualify.
    Lexical and deterministic: no embedding model, no cost."""
    text = (text or "").strip()
    claim_toks = tokens_of(claim)
    if not text or not claim_toks:
        return None
    paras = paragraphs(text)
    docs = [tokens_of(p.text) for p in paras]
    n = len(docs)
    if not n:
        return None
    df: Dict[str, int] = {}
    for d in docs:
        for t in set(d):
            df[t] = df.get(t, 0) + 1
    idf = lambda t: math.log(1 + n / (1 + df.get(t, 0)))   # noqa: E731

    def vec(toks: Sequence[str]) -> Dict[str, float]:
        tf: Dict[str, int] = {}
        for t in toks:
            tf[t] = tf.get(t, 0) + 1
        return {t: (1 + math.log(f)) * idf(t) for t, f in tf.items()}

    qv = vec(claim_toks)
    qn = math.sqrt(sum(x * x for x in qv.values())) or 1.0
    lead = int(n * FACTS_SHARE)
    best: Optional[Tuple[float, int]] = None
    for i, d in enumerate(docs):
        if not d or is_disposition(paras[i].text) or (i < lead and is_factual_narrative(paras[i].text)):
            continue
        dv = vec(d)
        dot = sum(w * dv[t] for t, w in qv.items() if t in dv)
        if not dot:
            continue
        sim = dot / (qn * (math.sqrt(sum(x * x for x in dv.values())) or 1.0))
        if best is None or sim > best[0]:
            best = (sim, i)
    if best is None:
        return None
    q = query_terms(claim)
    return {"similarity": round(min(best[0], 1.0), 4), **_narrowed(text, paras[best[1]], q or {t: 1.0 for t in set(claim_toks)})}
