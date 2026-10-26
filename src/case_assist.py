"""Case Assist: what to do about a citation whose proposition the judgment does not carry (Ratio Unconfirmed / Principle Not Found).

  * Scenario A (the cited judgment's own best paragraph is similar enough to the claim): right case, wrong pinpoint. The card shows the
    operative paragraph and its number.
  * Scenario B (nothing in the judgment is that close): the principle is absent. The proposition (never the case's name) is searched in the
    index by court tier (Supreme Court, the cited High Court, other High Courts), every hit is FETCHED and must itself carry the rule; the
    first tier with a qualifying authority wins. No qualifying hit means no card: an authority is never invented.

Similarity is lexical (TF-IDF cosine, `retrieval.best_paragraph`): deterministic, no embedding model, no cost. The model only rewords the
already-extracted excerpt into pleading style; a draft that quotes anything not in the excerpt is replaced by the verbatim template.
All four card types share one schema (`RecommendationCard`); this step emits the two scenario types.
"""
import hashlib
import json
import re
from typing import Callable, Dict, List, Optional

from src.diff_engine import best_match
from src.retrieval import best_paragraph, corroborated, is_complete_sentence, provisions

# Lexical cosine on legal paragraphs runs far below dense-embedding cosine, so the 0.78 of the product spec is recalibrated on the regression
# fixtures and live judgments (scripts/calibrate_case_assist.py) and kept in this one constant. Live run (5 landmark pairs): a proposition
# against the judgment that carries it scored 0.10-0.59 (low when the brief paraphrases heavily), against an unrelated judgment 0.10-0.25.
# 0.38 clears boilerplate overlap (arbitration / contract / claims vocabulary reaches ~0.30 on background paragraphs): a false pinpoint is worse than a replacement search, and A is only reached after the verifier said "not located".
SCENARIO_A_THRESHOLD = 0.38
MAX_QUERY_TERMS = 6
FETCHES_PER_TIER = 3
MAX_FETCHES = 6
MAX_SEARCHES = 6
MAX_ALTERNATES = 1
QUOTE_OK = 0.95
DISCLAIMER = ("Suggested from the court record for your due diligence: read the full judgment, confirm it is still good law and that it binds "
              "your forum before relying on it.")
NO_AUTHORITY_NOTICE = ("No binding Supreme Court or High Court authority meeting the corroboration threshold was identified for this proposition. "
                       "Manual primary-record review required.")
UNAVAILABLE_NOTICE = "The authority search could not be completed for this proposition. Manual primary-record review required."
TRIGGER = ("RATIO_UNCONFIRMED",)

_BENCH = re.compile(r"^\s*bench\s*:\s*(.+)$", re.I | re.M)
_TITLE_DATE = re.compile(r"\s+on\s+\d{1,2}\s+\w+,?\s+\d{4}\s*$", re.I)
_EQUIV = re.compile(r"equivalent citations?\s*:\s*([^\n]+)", re.I)
_QUOTED = re.compile(r"[\"“]([^\"”]{12,})[\"”]")


def bench_strength(text: str) -> Optional[str]:
    """Constitution (5+ judges) / Three-Judge / Division Bench from the 'Bench:' line of the header; None when it is not printed."""
    m = _BENCH.search((text or "")[:1_500])
    if not m:
        return None
    n = len([j for j in re.split(r",|\band\b", m.group(1)) if j.strip()])
    return "Constitution Bench" if n >= 5 else "Three-Judge Bench" if n == 3 else "Division Bench" if n >= 2 else None


def _bench_rank(label: Optional[str]) -> int:
    return {"Constitution Bench": 0, "Three-Judge Bench": 1, "Division Bench": 2}.get(label or "", 3)


_WEAKENED = ("CAUTION_DISTINGUISHED", "PARTIALLY_OVERRULED", "BENCH_CONFLICT", "NOT_BINDING")   # dead-on-point cards nest the current law instead


def triggered(v: Dict) -> bool:
    """A card that needs a corroborating or replacement authority (2026-10-24, wider than hard failures): Ratio Unconfirmed, Principle Not
    Found, Pinpoint Not Confirmed (green only by corroboration), a Semi-Verified Record whose judgment text was not read (never one awaiting
    counsel's typo decision), and any weakening later treatment."""
    from src.extractor import MIN_CONTENT_WORDS, content_words
    sub = (((v.get("analysis") or {}).get("substance_verification") or {}).get("status"))
    if v.get("verdict") in TRIGGER or sub == "PRINCIPLE_NOT_FOUND":
        return True
    if (v.get("discrepancy") or {}).get("kind") == "external":
        return False   # counsel decides the typo first; nothing is audited until then
    if v.get("verdict") == "UNVERIFIED_REFERENCE":
        return len(content_words(v.get("claim") or "", v.get("case_name") or "")) >= MIN_CONTENT_WORDS   # a bare 'See X' asserts nothing to back
    if v.get("verdict") == "VERIFIED_GOOD_LAW" and ((v.get("audit") or {}).get("reason") == "CORROBORATED"):
        return True
    return ((v.get("authority_audit") or {}).get("treatment_status") in _WEAKENED and v.get("verdict") in ("VERIFIED_GOOD_LAW", "RATIO_UNCONFIRMED"))


def replacement_only(v: Dict) -> bool:
    """No pinpoint search inside the cited record: its judgment text was not read (Semi-Verified) or a later court weakened it."""
    return v.get("verdict") == "UNVERIFIED_REFERENCE" or (v.get("authority_audit") or {}).get("treatment_status") in _WEAKENED


_DOC_ID = re.compile(r"indiankanoon\.org/doc/(\d+)", re.I)


def canonical_doc_url(href: Optional[str]) -> Optional[str]:
    """'https://indiankanoon.org/doc/{id}/' from any IndianKanoon document link (docfragment, with a query, http); None when it carries no numeric id."""
    m = _DOC_ID.search(href or "")
    return f"https://indiankanoon.org/doc/{m.group(1)}/" if m else None


def _case_name(title: str) -> str:
    return re.sub(r"\s+vs\.?\s+", " v. ", _TITLE_DATE.sub("", title or "").strip(), flags=re.I)


def _reporter(text: str, title: str) -> str:
    m = _EQUIV.search((text or "")[:1_500])
    if m and m.group(1).strip():
        return m.group(1).split(",")[0].strip()
    d = re.search(r"on\s+(\d{1,2}\s+\w+,?\s+\d{4})", title or "")
    return f"decided {d.group(1)}" if d else ""


def _tiers(court: Optional[str]) -> List[str]:
    from src.retriever import ik_doctype
    own = ik_doctype(court)
    tiers = ["supremecourt"] + ([own] if own and own not in ("supremecourt", "highcourts") else []) + ["highcourts"]
    return list(dict.fromkeys(tiers))


_HEADING_RUN = re.compile(r"(?:\b(?:[A-Z][A-Z'’&-]+|\d{1,3}[A-Z]?)\b[\s:,;.\-—–]*){3,}")
_ROLE = r"(?:learned\s+)?(?:counsel|advocate|senior\s+advocate)s?(?:\s+(?:for|appearing\s+for|on\s+behalf\s+of)\s+(?:the\s+)?\w+)?|(?:the\s+)?(?:petitioner|respondent|appellant|applicant|claimant|defendant|plaintiff|state|union|employer|employee|department|authority|board|tribunal|assessee|revenue)s?"
_SAYS = r"(?:contends?|contended|submits?|submitted|argues?|argued|urges?|urged|avers?|averred|alleges?|alleged|asserts?|asserted|states?|stated|pleads?|pleaded|claims?|claimed)"
_ARG_PREAMBLE = re.compile(
    r"\b(?:[A-Z][\w.&-]*\s+){0,3}[A-Z][\w.&-]*(?:'s|\u2019s)\s+(?:arguments?|submissions?|contentions?)\b|"
    rf"\bit\s+is\s+{_SAYS}\s+(?:by\s+(?:the\s+)?\w+\s+)?that\b|\b(?:{_ROLE})\s+{_SAYS}(?:\s+that)?\b|\b{_SAYS}\s+that\b|^\W*[A-Z]\.\s+", re.I)
_DATE = re.compile(r"(?:\b(?:dated|on)\s+)?\b\d{1,2}[./-]\d{1,2}[./-]\d{2,4}\b|\b\d{1,2}(?:st|nd|rd|th)?\s+\w+,?\s+\d{4}\b")
_WORD = re.compile(r"[A-Za-z][A-Za-z'’-]*|[.;:!?]|,")
_STOP = set("""a an the of in on at to for from by with and or nor but as is are was were be been being it its this that these those which who whom
whose where when while whether if then than so such not no any all each every both either neither some more most other another same also only
very has have had do does did can could may might shall should will would must into upon under over about after before within without between
through during against per via their there them they he she his her we our you your i""".split())
_DRAFTING = set("""argument arguments contends contention submission submissions learned counsel court courts judgment judgement hold holds held
present validity applying apply applied including include includes freely voluntarily executed knowledge implications dated being thereof
therein herein hereby aforesaid respective instant matter case cases party parties contractor employer petitioner respondent appellant
claimant principle principles ratio proposition argued argues contended contends submitted submits urged urges averred alleged asserted stated
states pleaded ought must cannot high issued""".split())


def _stop_word(w: str) -> bool:
    from src.verifier import _GENERIC_TERMS
    lw = w.lower()
    return lw in _STOP or lw in _DRAFTING or lw in _GENERIC_TERMS or len(lw) < 4


def _heading_and_body(claim: str):
    """(heading words, body text): an all-caps run of 3+ words is a heading, not part of the argument; its words are the best legal terms."""
    c = _DATE.sub(" ", claim or "")
    c = re.sub(r"^\s*\d{1,3}\s*[-—–.)]\s*", "", c)
    heads = [m.group(0) for m in _HEADING_RUN.finditer(c)]
    body = _HEADING_RUN.sub(" . ", c)
    return heads, _ARG_PREAMBLE.sub(" . ", body)


def _phrases(text: str, *, drop_acronyms: bool) -> List[str]:
    """Runs of 1-3 content words between function words / punctuation, in order, lower-cased (every phrase is a substring of the text)."""
    out, run = [], []
    for tok in _WORD.findall(text or ""):
        if re.match(r"[A-Za-z]", tok) and not _stop_word(tok) and not (drop_acronyms and len(tok) > 1 and tok.isupper()):
            run.append(tok.lower().replace("’", "'"))
            continue
        if run:
            out.append(run)
        run = []
    if run:
        out.append(run)
    phrases: List[str] = []
    for r in out:
        for i in range(0, len(r), 3):
            phrases.append(" ".join(r[i:i + 3]))
    return phrases


def proposition(claim: str) -> str:
    """The claim as a proposition: heading, numbering, 'X's Argument ... contends that', dates and party acronyms removed (falls back to the
    heading's words when nothing else is left). What counsel would plead, and what a judgment is compared with."""
    heads, body = _heading_and_body(claim)
    body = re.sub(r"\b[A-Z]{2,6}(?:'s)?\b", " ", body)
    body = re.sub(r"\s+([.;,])", r"\1", re.sub(r"\s+", " ", re.sub(r"(?:\s*\.\s*)+(?=\S)", " ", body))).strip(" .;,")
    if len(body.split()) < 4:
        body = " ".join(h.strip().lower() for h in heads) or body
    return (body[:1].upper() + body[1:] + ".") if body and body[-1] not in ".?!" else body


def match_text(claim: str) -> str:
    """What similarity and corroboration compare a judgment with: the proposition plus the heading's issue words."""
    heads, _ = _heading_and_body(claim)
    return (" ".join(h.strip().lower() for h in heads) + " " + proposition(claim)).strip()


def legal_terms(claim: str, terms_fn: Optional[Callable] = None, limit: int = 4) -> List[str]:
    """The legal terms of a claim for a search: heading words first (counsel names the issue there), multi-word phrases before single words, every
    term copied from the claim itself (never a case or party name, a date, or drafting filler). A model may propose the terms (`terms_fn`);
    each is kept only when it appears in the claim, and any failure falls back to the deterministic list."""
    claim = claim or ""
    low = re.sub(r"\s+", " ", claim.lower().replace("’", "'"))
    if terms_fn is not None:
        try:
            got = [t.strip().lower() for t in (terms_fn(claim) or []) if isinstance(t, str) and t.strip()]
            got = [t for t in dict.fromkeys(got) if t in low]
            if got:
                return got[:limit]
        except Exception:
            pass
    heads, body = _heading_and_body(claim)
    scored: List = []
    seen = set()
    for src, bonus, acr in (("\n".join(heads), 1.5, False), (body, 0.0, True)):
        for ph in _phrases(src, drop_acronyms=acr):
            if ph in seen or ph not in low:
                continue
            seen.add(ph)
            scored.append((-(len(ph.split()) + bonus), len(scored), ph))
    scored.sort()
    return [ph for _, _, ph in scored[:limit]]


_PROV = re.compile(r"\b(Section|Sec\.?|Article|Art\.?|Order|Rule|Clause|Regulation)\s+([IVXLC]+\b|\d+[A-Za-z]{0,2})((?:\s*\(\s*\w+\s*\))*)"
                   r"(?:\s+(?:Rule|Sub-?rule)\s+(\d+[A-Za-z]{0,2}(?:\s*\(\s*\w+\s*\))*))?", re.I)
_KIND = {"section": "Section", "sec": "Section", "article": "Article", "art": "Article", "order": "Order", "rule": "Rule", "clause": "Clause",
         "regulation": "Regulation"}


def provision_phrases(text: str) -> List[str]:
    """Statutory provisions as printed in the brief, normalised ('Sec. 34' -> 'Section 34'), any Act or Code: Section 143(3), Article 226,
    Order XXXVII Rule 3. Nothing is looked up or assumed: only what the text itself cites."""
    out: List[str] = []
    for m in _PROV.finditer(text or ""):
        if m.group(1).lower().rstrip(".") in ("clause", "rule") and not re.search(r"\d", m.group(2)):
            continue
        s = f"{_KIND[m.group(1).lower().rstrip('.')]} {m.group(2).upper() if m.group(2).isalpha() else m.group(2)}" + re.sub(r"\s+", "", m.group(3) or "")
        if m.group(4):
            s += " Rule " + re.sub(r"\s+", "", m.group(4))
        if s not in out:
            out.append(s)
    return out


def distill(claim: Optional[str], case_name: Optional[str] = None, terms_fn: Optional[Callable] = None) -> Dict[str, object]:
    """The pure legal proposition of a claim, for ANY branch of law: {rule, provisions, terms}. Party names (the card's own and capitalised
    run-ons), dates, headings and procedural framing ('Petitioner contends', 'learned counsel argued') are gone; what is left is the rule, the
    statutory sections it cites, and the ranked legal terms. Deterministic; never raises."""
    claim = claim or ""
    try:
        from src.commentary import clean_party
        from src.retriever import split_parties
        names = [clean_party(x) for x in split_parties(case_name or "")] if case_name else []
        stripped = claim
        for n in sorted((x for x in names if len(x) > 3), key=len, reverse=True):
            stripped = re.sub(re.escape(n), " ", stripped, flags=re.I)
        stripped = re.sub(r"(?<!\w)(?:v|vs)\.?(?!\w)", " ", stripped)   # what is left of 'A v. B' once the names are gone
        rule = proposition(stripped)
        return {"rule": rule, "provisions": provision_phrases(claim), "terms": legal_terms(stripped, terms_fn)}
    except Exception:
        return {"rule": "", "provisions": [], "terms": []}


def search_terms(claim: str, case_name: Optional[str], terms_fn: Optional[Callable]) -> List[str]:
    """What the index is asked: the cited provisions, then canonical doctrine terms the model may add (they need not appear in the brief; they only
    widen the search), then the claim's own ranked terms. Corroboration never uses the model's words."""
    base = distill(claim, case_name)
    canonical: List[str] = []
    if terms_fn is not None:
        try:
            canonical = [t.strip().lower() for t in (terms_fn(claim) or []) if isinstance(t, str) and 2 < len(t.strip()) <= 60][:2]
        except Exception:
            canonical = []
    out = list(dict.fromkeys([p.lower() for p in base["provisions"][:1]] + canonical + list(base["terms"])))  # type: ignore[arg-type]
    return out[:MAX_QUERY_TERMS]


def _rungs(terms: List[str]) -> List[str]:
    """The search ladder: the best three terms (multi-word ones quoted), then the single best term. A rung is only tried when the one before
    returned nothing, so an over-specific query degrades to a broad one."""
    q = lambda ts: " ".join(f'"{t}"' if " " in t else t for t in ts)   # noqa: E731
    rungs = [q(terms[:3])]
    if len(terms) > 1:
        rungs.append(q(terms[:1]))
    return rungs


def _pin(anchor: Optional[Dict]) -> Optional[str]:
    return str(anchor["para"]) if anchor and anchor.get("para") else None


def _template(claim: str, target: Dict, excerpt: str) -> Dict[str, str]:
    c = (claim or "").strip().rstrip(".")
    where = f", {target['reporter']}" if target.get("reporter") else ""
    para = f" at para {target['pinpoint_paragraph']}" if target.get("pinpoint_paragraph") else ""
    return {"formulation": f"It is submitted that {c[:1].lower() + c[1:]}." if c else "",
            "draft": f'{c}. See {target["case_name"]}{where}{para}: "{excerpt}"'}


def _faithful(draft: str, excerpt: str) -> bool:
    """Every quotation inside the draft is really in the excerpt (no model-invented words in the court's mouth)."""
    for q in _QUOTED.findall(draft or ""):
        m = best_match(q, excerpt)
        if m is None or m.ratio < QUOTE_OK:
            return False
    return True


def _drafted(claim: str, excerpt: str, target: Dict, draft_fn: Optional[Callable]) -> Dict[str, str]:
    base = _template(claim, target, excerpt)
    if draft_fn is None:
        return base
    try:
        got = draft_fn(claim, excerpt, f'{target["case_name"]}, {target.get("reporter") or ""}'.strip(", ")) or {}
        from src.hygiene import leaks
        f, d = str(got.get("formulation") or "").strip(), str(got.get("draft") or "").strip()
        if f and d and _faithful(d, excerpt) and excerpt in d and not leaks(f) and not leaks(d, exempt=[excerpt]):
            return {"formulation": f, "draft": d}
    except Exception:
        pass
    return base   # drift or failure: the verbatim excerpt template, never a dropped card


def _card(kind: str, v: Dict, framing: str, target: Dict, excerpt: str, claim: str, draft_fn, **extra) -> Dict:
    d = _drafted(claim, excerpt, target, draft_fn)
    cid = hashlib.sha1(f'{v.get("id")}|{kind}|{target["case_name"]}|{target.get("reporter")}'.encode()).hexdigest()[:12]
    return {"id": cid, "type": kind, "is_premium_tier": False, "issue_or_ground_anchor": claim, "framing_reason": framing,
            "advocate_style_formulation": d["formulation"], "target_citation": target, "operative_ratio_excerpt": excerpt,
            "ready_to_insert_draft_text": d["draft"], "actions": {"can_auto_replace": kind == "SCENARIO_B_REPLACEMENT", "can_copy": True},
            **extra}


def _scenario_a(v: Dict, claim: str, text: str, best: Dict, draft_fn) -> Dict:
    target = {"case_name": v.get("case_name") or "", "reporter": v.get("reporter") or v.get("citation") or "", "court": v.get("court") or "",
              "bench_strength": bench_strength(text), "pinpoint_paragraph": _pin(best.get("anchor"))}
    if canonical_doc_url(v.get("url")):
        target["url"] = canonical_doc_url(v.get("url"))
    target = {k: x for k, x in target.items() if x is not None}
    return _card("SCENARIO_A_PINPOINT", v, "Closest operative passage in the cited judgment. Check it against the pinpoint in the brief before relying on it.",
                 target, str(best["snippet"]), claim, draft_fn)


def _usable(best: Optional[Dict], claim: str) -> bool:
    """A pinpoint worth showing counsel: similar enough, a WHOLE sentence (never a clause cut from a longer one), and carrying the claim's terms together."""
    return bool(best) and best["similarity"] >= SCENARIO_A_THRESHOLD and is_complete_sentence(str(best["snippet"])) \
        and corroborated(str(best["snippet"]), claim)


def _candidate(hit: Dict, claim: str, doc_fn, cited_url: Optional[str]) -> Optional[Dict]:
    url = canonical_doc_url(hit.get("href"))   # a hit without a numeric document id can be neither fetched nor linked: never suggested
    if not url or url == canonical_doc_url(cited_url):
        return None
    text = doc_fn(url)
    if not text or not corroborated(text, claim):
        return None
    best = best_paragraph(text, claim)
    if not _usable(best, claim):
        return None
    bench = bench_strength(text)
    target = {"case_name": _case_name(hit.get("title") or ""), "reporter": _reporter(text, hit.get("title") or ""),
              "court": hit.get("docsource") or "", "url": url}
    if bench:
        target["bench_strength"] = bench
    if _pin(best.get("anchor")):
        target["pinpoint_paragraph"] = _pin(best["anchor"])
    return {"target": target, "excerpt": str(best["snippet"]), "sim": best["similarity"], "url": url}


def _scenario_b(v: Dict, claim: str, doc_fn, search_fn, draft_fn, terms_fn=None, match: Optional[str] = None, raw: Optional[str] = None) -> List[Dict]:
    match = match or claim
    own = distill(raw or match, v.get("case_name"))["terms"]
    issue = " ".join(own[:3]) or match   # a replacement must carry the ISSUE (the claim's own legal terms together), not every fact of the paragraph
    rungs = _rungs(search_terms(raw or match, v.get("case_name"), terms_fn))   # may be wider: provisions and canonical doctrine terms
    fetched = searches = 0
    for tier in _tiers(v.get("court")):
        if fetched >= MAX_FETCHES or searches >= MAX_SEARCHES:
            break
        found: List[Dict] = []
        hits: List[Dict] = []
        for q in rungs:   # an over-specific query degrades to a broader one; the first rung that answers is used
            if searches >= MAX_SEARCHES:
                break
            searches += 1
            hits = search_fn(f"{q} doctypes: {tier}") or []
            if hits:
                break
        for hit in hits[:FETCHES_PER_TIER]:
            if fetched >= MAX_FETCHES:
                break
            fetched += 1
            c = _candidate(hit, issue, doc_fn, v.get("url"))
            if c and c["target"]["case_name"].lower() != (v.get("case_name") or "").lower():
                found.append(c)
        if found:
            found.sort(key=lambda c: (_bench_rank(c["target"].get("bench_strength")), -c["sim"]))
            top, rest = found[0], found[1:1 + MAX_ALTERNATES]
            alts = []
            for r in rest:
                d = _drafted(claim, r["excerpt"], r["target"], draft_fn)
                alts.append({"target_citation": r["target"], "operative_ratio_excerpt": r["excerpt"], "ready_to_insert_draft_text": d["draft"]})
            return [_card("SCENARIO_B_REPLACEMENT", v, "The cited judgment does not state this principle. This authority does, in the passage below.",
                          top["target"], top["excerpt"], claim, draft_fn, disclaimer=DISCLAIMER, alternates=alts)]
    return []


def find_supporting(claim: str, case_name: str, exclude=(), *, doc_fn: Callable, search_fn: Callable, terms_fn: Optional[Callable] = None,
                    limit: int = 3) -> List[Dict]:
    """Supreme Court judgments that THEMSELVES state the proposition (fetched, corroborated, a whole sentence above the threshold), largest bench
    first, then the most recent: the candidates for a 'better alternative'. Excludes the cited case and any judgment in `exclude`."""
    from src.authority_auditor import title_date
    own = distill(claim, case_name)["terms"]
    issue = " ".join(own[:3]) or claim
    skip = {canonical_doc_url(u) for u in exclude if u}
    hits: List[Dict] = []
    for q in _rungs(search_terms(claim, case_name, terms_fn)):
        hits = search_fn(f"{q} doctypes: supremecourt") or []
        if hits:
            break
    found = []
    for hit in hits[:FETCHES_PER_TIER + 1]:
        if canonical_doc_url(hit.get("href")) in skip:
            continue
        c = _candidate(hit, issue, doc_fn, None)
        if c and c["target"]["case_name"].lower() != (case_name or "").lower():
            c["date"] = title_date(hit.get("title") or "")
            found.append(c)
    found.sort(key=lambda c: c["date"] or "", reverse=True)
    found.sort(key=lambda c: _bench_rank(c["target"].get("bench_strength")))   # stable: bench first, then the most recent
    return found[:limit]


def build_cards(v: Dict, *, doc_fn: Callable, search_fn: Callable, draft_fn: Optional[Callable] = None, terms_fn: Optional[Callable] = None) -> List[Dict]:
    """The Case Assist cards for one verdict ([] when it does not qualify or nothing trustworthy is found)."""
    raw = (v.get("claim") or "").strip()
    claim = proposition(raw) or raw
    match = match_text(raw) or raw
    if not triggered(v) or not claim:
        return []
    if replacement_only(v):   # the record may be a citing order, or the case is weakened: look for another authority, never a pinpoint in it
        return _scenario_b(v, claim, doc_fn, search_fn, draft_fn, terms_fn, match, raw)
    if not v.get("url"):
        return []
    text = doc_fn(v["url"])
    if not text:
        return []
    best = best_paragraph(text, match)
    if _usable(best, match):
        return [_scenario_a(v, claim, text, best, draft_fn)]
    return _scenario_b(v, claim, doc_fn, search_fn, draft_fn, terms_fn, match, raw)


def add_case_assist(v: Dict, doc_fn: Optional[Callable] = None, search_fn: Optional[Callable] = None, draft_fn: Optional[Callable] = None,
                    terms_fn: Optional[Callable] = None) -> Dict:
    """Set v['case_assist']. Silent on any failure (an outage leaves the card without a suggestion and never touches the verdict). Returns v."""
    try:
        from src.retriever import default_search, fetch_doc_text
        v["case_assist"] = build_cards(v, doc_fn=doc_fn or fetch_doc_text, search_fn=search_fn or default_search, draft_fn=draft_fn,
                                  terms_fn=terms_fn)
    except Exception:
        v["case_assist"] = []
    return v


def resolve(v: Dict, doc_fn: Optional[Callable] = None, search_fn: Optional[Callable] = None, draft_fn: Optional[Callable] = None,
            terms_fn: Optional[Callable] = None) -> Dict:
    """Case Assist for one verdict, ALWAYS resolving a qualifying card: case_assist_status 'found' (cards) or 'none' (the uniform notice, or the
    'could not be completed' notice when the document / search source failed). A card that does not qualify gets an empty list and no status."""
    v["case_assist"] = []
    if not triggered(v):
        return v
    try:
        from src.retriever import default_search, fetch_doc_text
        cards = build_cards(v, doc_fn=doc_fn or fetch_doc_text, search_fn=search_fn or default_search, draft_fn=draft_fn, terms_fn=terms_fn)
        failed = False
    except Exception:
        cards, failed = [], True
    v["case_assist"] = cards
    v["case_assist_status"] = "found" if cards else "none"
    if cards:
        v.pop("case_assist_notice", None)
    else:
        v["case_assist_notice"] = UNAVAILABLE_NOTICE if failed else NO_AUTHORITY_NOTICE
    return v


def make_draft_fn(client) -> Optional[Callable]:
    """A drafting pass over the extracted excerpt (pleading style only) for the configured model; None when no model is configured."""
    if client is None:
        return None
    from pydantic import BaseModel
    from src.llm import json_config, model_name, provider_name
    from src.resilience import LLM_MAX_RETRY_AFTER_S, retry_call

    class _Draft(BaseModel):
        formulation: str
        draft: str

    def draft(claim: str, excerpt: str, target: str) -> Dict[str, str]:
        prompt = ("You are drafting for an Indian advocate. Reword ONLY the EXCERPT below into (1) a one-sentence submission and (2) a short paragraph "
                  "ready to insert in a brief. You may quote the excerpt verbatim in quotation marks; never quote or state anything that is not in it. "
                  f"Do not add facts or authorities.\nPROPOSITION: {claim}\nAUTHORITY: {target}\nEXCERPT: {excerpt}\n"
                  'Return JSON {"formulation": "...", "draft": "..."}.')
        cfg = json_config(client, _Draft)

        def call():
            resp = client.models.generate_content(model=model_name(client=client), contents=prompt, config=cfg)
            return json.loads(resp.text)
        return retry_call(call, provider_name(client), max_retry_after=LLM_MAX_RETRY_AFTER_S)
    return draft


def make_terms_fn(client) -> Optional[Callable]:
    """A model pass that names the claim's legal doctrine in canonical terms. Used only to widen the SEARCH (`search_terms`); corroboration never uses them."""
    if client is None:
        return None
    from pydantic import BaseModel
    from src.llm import json_config, model_name, provider_name
    from src.resilience import LLM_MAX_RETRY_AFTER_S, retry_call

    class _Terms(BaseModel):
        terms: List[str]

    def pick(claim: str) -> List[str]:
        prompt = ("From the CLAIM below, give at most 4 short canonical legal search terms: the standard names of the doctrines, defences, clause types "
                  "or statutory concepts the claim turns on (for example 'economic duress', 'accord and satisfaction', 'locus standi', 'reassessment'). "
                  "You may use standard legal terminology that the claim does not spell out, but only for the legal rule: no party names, dates, "
                  "case names or whole sentences, and prefer the substantive doctrine over a Latin maxim.\n"
                  f'CLAIM: {claim[:1500]}\nReturn JSON {{"terms": ["..."]}}.')
        cfg = json_config(client, _Terms)

        def call():
            resp = client.models.generate_content(model=model_name(client=client), contents=prompt, config=cfg)
            return json.loads(resp.text)["terms"]
        return retry_call(call, provider_name(client), max_retry_after=LLM_MAX_RETRY_AFTER_S)
    return pick
