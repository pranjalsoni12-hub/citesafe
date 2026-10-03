"""The document-analysis JSON (document type, HITL status, every authority with its search plan)."""
from typing import Any, Dict, List, Optional

from src.acronyms import resolved_acronyms
from src.compilation import Parsed
from src.extractor import extract_sections, is_vendor_citation
from src.retriever import citation_variants, exact_citation, plan_queries, split_parties

HITL_MESSAGE = (
    "This document appears to be a Standalone Judgment Compilation / List of Authorities. Substantive propositions "
    "cannot be evaluated for misquotation without the accompanying brief. Please upload the primary petition/brief "
    "to verify proposition alignment, or proceed with citation existence checks only.")

GENUINE, PAUSED, SUSPECT = "GENUINE_PRECEDENT", "PROPOSITION_UNVERIFIABLE_WITHOUT_BRIEF", "SUSPECT_UNRESOLVED"


def reporter_info(citation: Optional[str]) -> Dict[str, Any]:
    variants = citation_variants(citation)
    proprietary = bool(variants) and all(is_vendor_citation(v) for v in variants)
    return {"citation": citation, "reporter_type": "PROPRIETARY" if proprietary else "NEUTRAL / OPEN",
            "skip_tier_1_lookup": exact_citation(citation) is None}


def _acronyms(title: str) -> List[Dict[str, str]]:
    seen, out = set(), []
    for side in split_parties(title) or [title]:
        for item in resolved_acronyms(side):
            key = (item["raw"], item["expanded"])
            if key not in seen:
                seen.add(key)
                out.append(item)
    return out


def build_analysis(parsed: Parsed, document_analysis: Dict[str, Any], outcomes: Optional[Dict[str, str]] = None,
                   paused: bool = False) -> Dict[str, Any]:
    """`outcomes` maps citation id -> 'exists' | 'suspect' once the authorities have been checked."""
    outcomes = outcomes or {}
    out: List[Dict[str, Any]] = []
    parent_titles = {a["serial_no"]: a["canonical_title"] for a in parsed.authorities["authorities"]}
    for c in parsed.citations:
        meta = parsed.meta.get(c["id"], {})
        verdict = PAUSED if paused else {"exists": GENUINE, "suspect": SUSPECT}.get(outcomes.get(c["id"], ""))
        out.append({
            "serial_no": meta.get("serial") or c.get("serial_no"),
            "canonical_title": c["case_name"] or c["raw_text"],
            "raw_text_in_draft": meta.get("raw_snippet") or c["raw_text"],
            "found_on_pages": sorted(set(meta.get("pages", [])) | set(meta.get("brief_pages", []))),
            "appearance_type": "PRIMARY_AUTHORITY",
            "embedded_under_case": None,
            "name_source": meta.get("name_source"),
            "statutory_acronyms_resolved": _acronyms(c["case_name"] or ""),
            "reporter_info": reporter_info(c["reporter"]),
            "search_queries": plan_queries(c["case_name"] or c["raw_text"], c["reporter"], c["year"], c["court"],
                                           extract_sections(c["claimed_holding"])),
            "preliminary_verdict": verdict,
        })
    next_serial = len(out) + 1
    for a in parsed.authorities["authorities"]:
        for s in a["secondary_citations_embedded"]:
            out.append({
                "serial_no": next_serial,
                "canonical_title": s["cited_as"],
                "raw_text_in_draft": s["quoted_context"],
                "found_on_pages": [s["page_number"]],
                "appearance_type": "EMBEDDED_SECONDARY_REFERENCE",
                "embedded_under_case": parent_titles.get(a["serial_no"], a["canonical_title"]),
                "statutory_acronyms_resolved": _acronyms(s["cited_as"]),
                "reporter_info": reporter_info(s["citation"]),
                "search_queries": plan_queries(s["cited_as"], s["citation"]),
                "preliminary_verdict": None,   # embedded references are recorded, never verified
            })
            next_serial += 1
    doc = dict(document_analysis)
    doc["total_authorities_detected"] = len(out)
    doc["hitl_status"] = "PAUSED_NEEDS_BRIEF" if paused else "NONE"
    doc.pop("signals", None)
    return {"document_analysis": doc, "authorities": out}
