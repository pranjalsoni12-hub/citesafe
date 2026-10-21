"""The derived taxonomy: two separate classifications of one citation (is the citation real, and does the court's reasoning support the point),
plus a plain comparison and the place for external commentary. Pure and deterministic: it only restates what the engine already decided
(`verdict`, `discrepancy`, the grounding fields); the engine statuses and the integrity score are unchanged.

citation_status:  VERIFIED | TYPO_CORRECTED | FABRICATED_OR_UNINDEXED
substance_status: PRINCIPLE_MATCHES | PRINCIPLE_NOT_FOUND | CONTRARY_RULING | NOT_ASSESSED (the judgment text was not read, so nothing is claimed)
"""
from typing import Any, Dict, List, Optional

from src.diff_engine import anchor_label, word_diff

_SUBSTANCE = {
    "VERIFIED_GOOD_LAW": ("PRINCIPLE_MATCHES", "Legal Principle Matches", "emerald",
                          "The court's reasoning supports the legal point counsel asserted, whether counsel quoted, paraphrased or condensed it."),
    "EXISTENCE_CONFIRMED": ("PRINCIPLE_MATCHES", "Existence Only", "emerald",
                            "The authority exists in the court record. No proposition was submitted, so none was tested."),
    "RATIO_UNCONFIRMED": ("PRINCIPLE_NOT_FOUND", "Principle Not Found in Judgment", "amber",
                          "The judgment is genuine, but the specific rule claimed was not laid down, affirmed or articulated by the bench in the text checked."),
    "MISQUOTED_JUDGMENT": ("CONTRARY_RULING", "Contrary Ruling by Court", "rose",
                           "The court held the opposite of what counsel asserted, or the claim attributes to it something it never decided."),
    "UNVERIFIED_REFERENCE": ("NOT_ASSESSED", "Not Assessed", "slate",
                             "The authority is real, but its judgment text was not read, so counsel's proposition was not compared with it."),
    "FABRICATED_PRECEDENT": ("NOT_ASSESSED", "Not Assessed", "slate",
                             "No record of this citation was found, so there is no judgment to compare the proposition with."),
}
_VERIFIED_TIP = "This case citation exists in official court and registry records with matching party names and reporter details."


def _d(x: Any) -> Dict[str, Any]:
    """A dict, or an empty one: older saved runs hold None, strings or half-built blocks where newer ones hold dicts."""
    return x if isinstance(x, dict) else {}


def _s(x: Any) -> str:
    return x if isinstance(x, str) else ""


def _c(x: Any) -> str:
    """A citation string from a string or from {'citation': ...}."""
    return x if isinstance(x, str) else _s(_d(x).get("citation"))


def _citation(v: Dict[str, Any]) -> Dict[str, Any]:
    cited = _s(v.get("citation"))
    d = _d(v.get("discrepancy"))
    kind = d.get("kind")
    details = {"has_typo": False, "original_citation": _s(v.get("original_citation")) or cited, "corrected_citation": cited, "note": ""}
    if v.get("verdict") == "FABRICATED_PRECEDENT":
        return {"status": "FABRICATED_OR_UNINDEXED", "badge_text": "Unindexed / Unknown Citation", "badge_color": "rose",
                "tooltip_explanation": "This citation could not be located in judicial repositories, so it may be a mistake or a hallucination. Check it against the official report.",
                "typo_details": {**details, "original_citation": cited, "corrected_citation": None}}
    original = corrected = None
    if kind == "corrected":
        original, corrected = d.get("original_citation"), d.get("verified_citation") or cited
    elif kind == "name":
        original, corrected = f'{d.get("cited_name")}, {d.get("cited")}', d.get("suggested_citation")
    elif kind == "external":
        original, corrected = d.get("cited"), d.get("suggested_citation") or d.get("court_records")
    elif kind == "internal":
        typos = d.get("typos") if isinstance(d.get("typos"), list) else []
        original = _c(typos[0]) if typos else None
        corrected = _c(d.get("valid"))
    elif _s(v.get("original_citation")):
        original, corrected = v["original_citation"], cited
    if original and corrected:
        return {"status": "TYPO_CORRECTED", "badge_text": "Citation Corrected", "badge_color": "amber",
                "tooltip_explanation": "The citation in the brief has a clerical or reporter typo, but it resolves to a verifiable court record. The correction is logged in the audit trail.",
                "typo_details": {"has_typo": True, "original_citation": original, "corrected_citation": corrected,
                                 "note": f"{original} corrected to {corrected}"}}
    return {"status": "VERIFIED", "badge_text": "Citation Verified", "badge_color": "emerald", "tooltip_explanation": _VERIFIED_TIP, "typo_details": details}


def _diff(v: Dict[str, Any], status: str) -> Dict[str, Any]:
    claim, held = _s(v.get("claim")), _s(v.get("actual_holding"))
    if status == "CONTRARY_RULING":
        ops = v.get("diff_ops") if isinstance(v.get("diff_ops"), list) else None
        if not ops and claim and held:
            ops = word_diff(claim, held)[0]
        return {"is_distortion": True, "summary_of_contrast": _s(v.get("reason")) or "The court's holding is the opposite of counsel's proposition.",
                "counsel_claimed": claim, "court_actual_holding": held, "text_difference": ops or []}
    if status == "PRINCIPLE_NOT_FOUND":
        return {"is_distortion": False,
                "summary_of_contrast": "The closest passage found in the judgment does not state or apply the rule counsel asserted, so it stops short of endorsing it. "
                                       "Check the pinpoint paragraph before relying on the point."}
    if status == "PRINCIPLE_MATCHES":
        return {"is_distortion": False, "summary_of_contrast": "Counsel's proposition corresponds to the court's reasoning at the passage shown."}
    return {"is_distortion": False, "summary_of_contrast": "No comparison was made: the judgment text was not available for this authority."}


def suggested_query_terms(v: Dict[str, Any]) -> List[str]:
    from src.extractor import extract_sections
    terms = [t for t in (_s(v.get("case_name")),) if t]
    terms += [s for s in extract_sections(_s(v.get("claim")))[:2]]
    return terms


def audit_for(v: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """The Verification Audit of a card: the one the verifier made, else derived from the stored fields (older runs). None when no claim was compared."""
    a = v.get("audit")
    if isinstance(a, dict) and a.get("outcome"):
        return a
    try:
        from src.diff_engine import anchor_label
        from src.verifier import make_audit
        anchor, snippet = v.get("source_anchor"), v.get("judgment_holding_snippet")
        verdict = v.get("verdict")
        if verdict == "VERIFIED_GOOD_LAW" and snippet and not (v.get("evidence") or {}).get("quotation_accuracy") == "reference_only":
            return make_audit("VERIFIED", "ADOPTED", anchor if isinstance(anchor, dict) else None, snippet)
        if verdict == "RATIO_UNCONFIRMED":
            return make_audit("UNCONFIRMED", "ABSENT", anchor if isinstance(anchor, dict) else None, snippet)
        if verdict == "MISQUOTED_JUDGMENT":
            return make_audit("CONTRARY", "OPPOSITE_RULE", anchor if isinstance(anchor, dict) else None, snippet)
    except Exception:
        return None
    return None


def attach(v: Dict[str, Any]) -> Dict[str, Any]:
    """Set v['analysis'] from the verdict as it stands NOW, keeping commentary already fetched for the card. Returns v."""
    kept = _d(_d(v.get("analysis")).get("external_resources"))
    a = derive(v)
    if isinstance(kept.get("commentary_and_analysis"), list) and kept["commentary_and_analysis"] or kept.get("commentary_status"):
        a["external_resources"] = {**a["external_resources"], **{k: kept[k] for k in kept if k in ("commentary_and_analysis", "commentary_status")}}
    v["analysis"] = a
    v["audit"] = audit_for(v)
    return v


def _minimal(v: Dict[str, Any]) -> Dict[str, Any]:
    """The schema with safe empty values: what an unreadable legacy card gets, so the web and the PDF never meet a missing key."""
    status, badge, colour, tip = _SUBSTANCE["UNVERIFIED_REFERENCE"]
    return {
        "citation_verification": {"status": "VERIFIED", "badge_text": "Citation Verified", "badge_color": "emerald", "tooltip_explanation": _VERIFIED_TIP,
                                  "typo_details": {"has_typo": False, "original_citation": _s(v.get("citation")), "corrected_citation": _s(v.get("citation")), "note": ""}},
        "substance_verification": {"status": status, "badge_text": badge, "badge_color": colour, "tooltip_explanation": tip},
        "court_analysis": {"what_counsel_argued": _s(v.get("claim")), "what_court_actually_held": None,
                           "closest_passage": {"text": None, "paragraph_or_line": None}, "diff_analysis": _diff({}, "NOT_ASSESSED")},
        "external_resources": {"official_sources": {"indiankanoon_url": _s(v.get("url")) or None, "has_official_court_copy": False, "court_copy_download_url": None},
                               "commentary_and_analysis": [], "suggested_query_terms": []},
    }


def derive(v: Any) -> Dict[str, Any]:
    """The schema object for one stored verdict dict. Never raises and never leaves a key out, however old or damaged the saved card is."""
    v = _d(v)
    try:
        status, badge, colour, tip = _SUBSTANCE.get(v.get("verdict") or "", _SUBSTANCE["UNVERIFIED_REFERENCE"])
        if v.get("verdict") == "VERIFIED_GOOD_LAW" and _d(v.get("audit")).get("reason") == "CORROBORATED":
            badge, colour = "Principle Matches · Pinpoint Not Confirmed", "amber"
            tip = ("The judgment carries the terms of counsel's proposition together (its headnote or conclusion), but the paragraph stating the "
                   "rule was not located. Confirm the pinpoint paragraph before relying on it.")
        anchor = _d(v.get("source_anchor"))
        held = _s(v.get("actual_holding")) or (_s(v.get("reason")) if status == "PRINCIPLE_MATCHES" and v.get("verdict") != "EXISTENCE_CONFIRMED" else "")
        return {
            "citation_verification": _citation(v),
            "substance_verification": {"status": status, "badge_text": badge, "badge_color": colour, "tooltip_explanation": tip},
            "court_analysis": {
                "what_counsel_argued": _s(v.get("claim")),
                "what_court_actually_held": held or None,
                "closest_passage": {"text": _s(v.get("judgment_holding_snippet")) or None, "paragraph_or_line": anchor_label(anchor) or None},
                "diff_analysis": _diff(v, status),
            },
            "external_resources": {
                "official_sources": {"indiankanoon_url": _s(v.get("url")) or None, "has_official_court_copy": False, "court_copy_download_url": None},
                "commentary_and_analysis": [],
                "suggested_query_terms": suggested_query_terms(v),
            },
        }
    except Exception:
        return _minimal(v)
