"""Every authority the product itself suggests, in one shape and through one routing door, so it is graded on the SAME three axes as a brief
citation (src/evals.py): the Premium Fortifier's supporting authority, a Case Assist pinpoint / replacement / alternate, and the Authority
Auditor's better alternative (the overruling judgment, a registry's governing law, or a larger-bench judgment for a weakened case).

* `collect` normalises what the producers returned (no lookup, no model).
* `route` is the deterministic precheck, before anything is spent: the authority is an IndianKanoon document, the excerpt shown with it is
  really in that judgment, and its name, forum and citation fit the judgment (read once with the run's own doc_fn; no model).
* `citation_of` is the RawCitation the production pipeline then verifies like any brief citation (`expected` = what a suggestion must be:
  real, good law, its excerpt verbatim).
Metadata only ever leaves this module for telemetry (source, kind, status), never a name, a proposition or a passage.
"""
import re
from typing import Callable, Dict, List, Optional

from src.case_assist import QUOTE_OK, canonical_doc_url, proposition as claim_proposition

SOURCES = ("fortifier", "case_assist", "assist_alternate", "alternative")
# what the routing door found (fixed words, for traces): ROUTED = passed the precheck (the pipeline decides the rest)
ROUTED, UNGROUNDED, MISQUOTED, MISMATCH, TYPO, UNREACHABLE = ("ROUTED", "UNGROUNDED", "EXCERPT_NOT_IN_JUDGMENT", "IDENTITY_MISMATCH",
                                                              "CITATION_TYPO", "UNREACHABLE")
PRECHECK_FAILED = (UNGROUNDED, MISQUOTED, MISMATCH, TYPO)
_DEAD = ("OVERRULED", "SUPERSEDED_BY_STATUTE", "REVERSED")
HEADER_CHARS = 4_000


def _suggested(source: str, kind: str, target: Dict, excerpt: Optional[str], prop: Optional[str], generated: List[Optional[str]],
               card_id: Optional[str]) -> Dict:
    cite = (target.get("reporter") or target.get("citation") or "").strip()
    return {"source": source, "kind": kind, "case_name": (target.get("case_name") or "").strip(),
            "citation": "" if cite.lower().startswith("decided") else cite,   # 'decided 12 March, 2021' is a date, not a citation
            "court": (target.get("court") or "").strip(), "url": canonical_doc_url(target.get("url")) or (target.get("url") or ""),
            "excerpt": (excerpt or "").strip(), "proposition": (prop or "").strip(), "generated": [g for g in generated if g], "card_id": card_id}


def _court(bench_metric: Optional[str]) -> str:
    return (bench_metric or "").split(",")[0].strip()


def collect(cards: List[Dict], fortifier: Optional[Dict] = None) -> List[Dict]:
    """Every suggested authority in the run, in the order a reader meets them: per card its Case Assist cards (and their alternates), then
    its later-treatment block's better alternative; then the Fortifier's supporting authority. Pure."""
    out: List[Dict] = []
    for v in cards or []:
        claim = (v.get("claim") or "").strip()
        for c in v.get("case_assist") or []:
            prop = c.get("issue_or_ground_anchor") or claim_proposition(claim) or claim
            out.append(_suggested("case_assist", c.get("type") or "", c.get("target_citation") or {}, c.get("operative_ratio_excerpt"), prop,
                                  [c.get("advocate_style_formulation"), c.get("ready_to_insert_draft_text")], v.get("id")))
            for a in c.get("alternates") or []:
                out.append(_suggested("assist_alternate", c.get("type") or "", a.get("target_citation") or {}, a.get("operative_ratio_excerpt"),
                                      prop, [a.get("ready_to_insert_draft_text")], v.get("id")))
        block = v.get("authority_audit") or {}
        alt = block.get("better_alternative") or {}
        if alt.get("case_name"):
            dead = block.get("treatment_status") in _DEAD
            lt = block.get("later_treatment") or {}
            # the overruling judgment holds the CHANGED rule: it is verified for what the later court held, never for the dead proposition
            prop = (lt.get("held") or "") if dead else (block.get("asserted_proposition") or claim)
            out.append(_suggested("alternative", "dead_on_point" if dead else "weakened",
                                  {"case_name": alt["case_name"], "reporter": alt.get("citation"), "url": alt.get("url"), "court": _court(alt.get("bench_metric"))},
                                  alt.get("excerpt"), prop, [alt.get("reason_to_substitute"), lt.get("held"), lt.get("effect")], v.get("id")))
    b = (fortifier or {}).get("block") if (fortifier or {}).get("status") == "found" else None
    if isinstance(b, dict):
        out.append(_suggested("fortifier", "ground", {"case_name": b.get("recommended_authority_name"), "reporter": b.get("recommended_authority_citation"),
                                                      "url": b.get("recommended_authority_url"), "court": _court(b.get("bench_metric"))},
                              b.get("authority_excerpt"), b.get("proposition"),
                              [b.get("gap"), b.get("strategic_impact"), b.get("authority_ratio"), b.get("mogha_drafted_block")], None))
    return out


_TOKEN = re.compile(r"[A-Za-z]+|\d+")


def citation_check(cite: Optional[str], text: str) -> str:
    """'confirmed' (the citation is printed in the judgment's header), 'typo' (the same reporter series with exactly one number different,
    the rule for a brief's citation variants), 'unconfirmed' (not printed: vendor citations often are not; no objection) or 'none'."""
    if not cite or not re.search(r"\d", cite):
        return "none"
    key = re.sub(r"[^a-z0-9]", "", cite.lower())
    head = (text or "")[:HEADER_CHARS]
    if key and key in re.sub(r"[^a-z0-9]", "", head.lower()):
        return "confirmed"
    want = _TOKEN.findall(cite)
    toks = _TOKEN.findall(head)
    for i in range(0, max(0, len(toks) - len(want) + 1)):
        win = toks[i:i + len(want)]
        diff = [a != b for a, b in zip(want, win)]
        if sum(diff) == 1 and all((a.isdigit() == b.isdigit()) and (a.isdigit() or a.lower() == b.lower()) for a, b in zip(want, win)) \
                and want[diff.index(True)].isdigit():
            return "typo"
    return "unconfirmed"


def route(s: Dict, doc_fn: Callable) -> Dict:
    """The precheck of one suggested authority (no model): {status, doc_id, checks}. UNREACHABLE when the judgment could not be read (a
    lookup failure is never scored 0); UNGROUNDED when there is no IndianKanoon document behind it; EXCERPT_NOT_IN_JUDGMENT when the passage
    shown is not in that judgment; IDENTITY_MISMATCH when the name or forum does not fit it; CITATION_TYPO when the citation shown is a
    near-miss of the judgment's own; else ROUTED."""
    from src.authority_auditor import doc_id
    from src.diff_engine import best_match
    from src.evidence import forum_from_text, forum_from_title, forum_plausible
    from src.verifier import title_matches
    url = canonical_doc_url(s.get("url"))
    if not url:
        return {"status": UNGROUNDED, "doc_id": None, "checks": {"ik_document": False}}
    try:
        text = doc_fn(url) or ""
    except Exception:
        return {"status": UNREACHABLE, "doc_id": doc_id(url), "checks": {}}
    if not text.strip():
        return {"status": UNGROUNDED, "doc_id": doc_id(url), "checks": {"ik_document": False}}
    checks: Dict[str, object] = {"ik_document": True}
    if s.get("excerpt"):
        m = best_match(s["excerpt"], text)
        checks["excerpt_in_judgment"] = bool(m is not None and m.ratio >= QUOTE_OK)
    head = text.lstrip()[:800]
    title = head.split("\n", 1)[0]
    checks["name"] = bool(s.get("case_name")) and (title_matches(s["case_name"], title) or title_matches(s["case_name"], head))
    checks["forum"] = forum_plausible(s.get("court"), s.get("citation"), forum_from_text(text) or forum_from_title(title))
    checks["citation"] = citation_check(s.get("citation"), text)
    if checks.get("excerpt_in_judgment") is False:
        status = MISQUOTED
    elif not (checks["name"] and checks["forum"]):
        status = MISMATCH
    elif checks["citation"] == "typo":
        status = TYPO
    else:
        status = ROUTED
    return {"status": status, "doc_id": doc_id(url), "checks": checks}


def precheck_axes(s: Dict, status: str) -> Dict[str, str]:
    """The three axes of a suggestion that failed the precheck, as the brief-citation vocabulary names them: no judgment behind it is a
    fabricated authority; a passage not in the judgment puts words in the court's mouth (Misquoted, Distorted); a name, forum or citation
    that does not fit the judgment is an unverified reference. Nothing was audited."""
    quoted = bool(s.get("excerpt"))
    if status == UNREACHABLE:
        return {"citation": "UNRESOLVED", "precedent": "NOT_AUDITED", "quotation": "NOT_APPLICABLE"}
    if status == UNGROUNDED:
        return {"citation": "FABRICATED_PRECEDENT", "precedent": "NOT_AUDITED", "quotation": "DISTORTED" if quoted else "NOT_APPLICABLE"}
    if status == MISQUOTED:
        return {"citation": "MISQUOTED_JUDGMENT", "precedent": "NOT_AUDITED", "quotation": "DISTORTED"}
    return {"citation": "UNVERIFIED_REFERENCE", "precedent": "NOT_AUDITED", "quotation": "VERBATIM" if quoted else "NOT_APPLICABLE"}


def claim_text(s: Dict) -> str:
    """The proposition the authority is suggested for, with its excerpt quoted as the court's words (what counsel would paste)."""
    prop = s.get("proposition") or ""
    if s.get("excerpt"):
        return f'{prop} The Court held: "{s["excerpt"]}"'.strip()
    return prop


def citation_of(s: Dict, i: int = 1):
    """The suggested authority as a RawCitation for the production pipeline (names sanitised as for any brief)."""
    from src.extractor import sanitize_case_name
    from src.types import RawCitation
    cite = s.get("citation") or None
    year = re.search(r"\b(1[89]\d\d|20\d\d)\b", cite or "")
    return RawCitation(id=f"S{i}", raw_text=cite or s.get("case_name") or "", case_name=sanitize_case_name(s.get("case_name") or ""),  # type: ignore[typeddict-item]
                       reporter=cite, year=int(year.group(1)) if year else None, court=s.get("court") or None, claimed_holding=claim_text(s),
                       serial_no=None)


def expected(s: Dict, record_id: str = "") -> Dict:
    """What every suggested authority must be, as a golden record the graders read: real and verified for the proposition it is suggested for
    (existence only when nothing is stated for it), no adverse later treatment (caution / not binding acceptable), its excerpt verbatim. A
    fabricated or contrary authority, dead law or an altered excerpt is a critical failure: the product put it in front of counsel."""
    return {"id": f"{record_id}:{s.get('source')}", "critical": True, "expected_flags": [],
            "expected_citation_status": "VERIFIED_GOOD_LAW" if s.get("proposition") else "EXISTENCE_CONFIRMED",
            "expected_precedent_status": "NO_ADVERSE_TREATMENT_FOUND",
            "expected_quotation_accuracy": "VERBATIM" if s.get("excerpt") else "NOT_APPLICABLE",
            "also_acceptable": {"expected_precedent_status": ["CAUTION_DISTINGUISHED", "NOT_BINDING"]},
            "must_not": {"expected_citation_status": ["FABRICATED_PRECEDENT", "MISQUOTED_JUDGMENT"],
                         "expected_precedent_status": list(_DEAD) + ["PARTIALLY_OVERRULED"],
                         "expected_quotation_accuracy": ["ALTERED", "DISTORTED"]}}
