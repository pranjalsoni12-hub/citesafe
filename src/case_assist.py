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
from src.retrieval import best_paragraph, corroborated, provisions

# Lexical cosine on legal paragraphs runs far below dense-embedding cosine, so the 0.78 of the product spec is recalibrated on the regression
# fixtures and live judgments (scripts/calibrate_case_assist.py) and kept in this one constant. Live run (5 landmark pairs): a proposition
# against the judgment that carries it scored 0.10-0.59 (low when the brief paraphrases heavily), against an unrelated judgment 0.10-0.25.
# 0.38 clears boilerplate overlap (arbitration / contract / claims vocabulary reaches ~0.30 on background paragraphs): a false pinpoint is worse than a replacement search, and A is only reached after the verifier said "not located".
SCENARIO_A_THRESHOLD = 0.38
MAX_QUERY_TERMS = 6
FETCHES_PER_TIER = 3
MAX_FETCHES = 6
MAX_ALTERNATES = 1
QUOTE_OK = 0.95
DISCLAIMER = ("Suggested from the court record for your due diligence: read the full judgment, confirm it is still good law and that it binds "
              "your forum before relying on it.")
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


def triggered(v: Dict) -> bool:
    sub = (((v.get("analysis") or {}).get("substance_verification") or {}).get("status"))
    return v.get("verdict") in TRIGGER or sub == "PRINCIPLE_NOT_FOUND"


def _case_name(title: str) -> str:
    return re.sub(r"\s+vs\.?\s+", " v. ", _TITLE_DATE.sub("", title or "").strip(), flags=re.I)


def _reporter(text: str, title: str) -> str:
    m = _EQUIV.search((text or "")[:1_500])
    if m and m.group(1).strip():
        return m.group(1).split(",")[0].strip()
    d = re.search(r"on\s+(\d{1,2}\s+\w+,?\s+\d{4})", title or "")
    return d.group(1) if d else ""


def _tiers(court: Optional[str]) -> List[str]:
    from src.retriever import ik_doctype
    own = ik_doctype(court)
    tiers = ["supremecourt"] + ([own] if own and own not in ("supremecourt", "highcourts") else []) + ["highcourts"]
    return list(dict.fromkeys(tiers))


def query_for(claim: str) -> str:
    """A concise search of the proposition itself: its statutory provisions and its first distinctive words (never party names)."""
    from src.verifier import distinctive_terms
    terms = [re.sub(r"_", " ", p) for p in provisions(claim)][:2] + distinctive_terms(claim)
    return " ".join(list(dict.fromkeys(terms))[:MAX_QUERY_TERMS])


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
        f, d = str(got.get("formulation") or "").strip(), str(got.get("draft") or "").strip()
        if f and d and _faithful(d, excerpt) and excerpt in d:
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
    target = {k: x for k, x in target.items() if x is not None}
    return _card("SCENARIO_A_PINPOINT", v, "The cited judgment does state this principle, but not where the brief points. Cite the operative paragraph below.",
                 target, str(best["snippet"]), claim, draft_fn)


def _candidate(hit: Dict, claim: str, doc_fn, cited_url: Optional[str]) -> Optional[Dict]:
    url = hit.get("href")
    if not url or url == cited_url:
        return None
    text = doc_fn(url)
    if not text or not corroborated(text, claim):
        return None
    best = best_paragraph(text, claim)
    if not best or best["similarity"] < SCENARIO_A_THRESHOLD:
        return None
    bench = bench_strength(text)
    target = {"case_name": _case_name(hit.get("title") or ""), "reporter": _reporter(text, hit.get("title") or ""),
              "court": hit.get("docsource") or ""}
    if bench:
        target["bench_strength"] = bench
    if _pin(best.get("anchor")):
        target["pinpoint_paragraph"] = _pin(best["anchor"])
    return {"target": target, "excerpt": str(best["snippet"]), "sim": best["similarity"], "url": url}


def _scenario_b(v: Dict, claim: str, doc_fn, search_fn, draft_fn) -> List[Dict]:
    q = query_for(claim)
    if not q:
        return []
    fetched = 0
    for tier in _tiers(v.get("court")):
        if fetched >= MAX_FETCHES:
            break
        found: List[Dict] = []
        for hit in (search_fn(f"{q} doctypes: {tier}") or [])[:FETCHES_PER_TIER]:
            if fetched >= MAX_FETCHES:
                break
            fetched += 1
            c = _candidate(hit, claim, doc_fn, v.get("url"))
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


def build_cards(v: Dict, *, doc_fn: Callable, search_fn: Callable, draft_fn: Optional[Callable] = None) -> List[Dict]:
    """The Case Assist cards for one verdict ([] when it does not qualify or nothing trustworthy is found)."""
    claim = (v.get("claim") or "").strip()
    if not triggered(v) or not claim or not v.get("url"):
        return []
    text = doc_fn(v["url"])
    if not text:
        return []
    best = best_paragraph(text, claim)
    if best and best["similarity"] >= SCENARIO_A_THRESHOLD:
        return [_scenario_a(v, claim, text, best, draft_fn)]
    return _scenario_b(v, claim, doc_fn, search_fn, draft_fn)


def add_case_assist(v: Dict, doc_fn: Optional[Callable] = None, search_fn: Optional[Callable] = None, draft_fn: Optional[Callable] = None) -> Dict:
    """Set v['case_assist']. Silent on any failure (an outage leaves the card without a suggestion and never touches the verdict). Returns v."""
    try:
        from src.retriever import default_search, fetch_doc_text
        v["case_assist"] = build_cards(v, doc_fn=doc_fn or fetch_doc_text, search_fn=search_fn or default_search, draft_fn=draft_fn)
    except Exception:
        v["case_assist"] = []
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
