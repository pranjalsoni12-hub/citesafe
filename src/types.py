from typing_extensions import NotRequired
from typing import TypedDict, List, Optional, Literal, Dict

CitationStatus = Literal[
    "VERIFIED_GOOD_LAW",
    "MISQUOTED_JUDGMENT",
    "FABRICATED_PRECEDENT",
    "RATIO_UNCONFIRMED",      # the authority exists but the asserted proposition could not be located in its holding (50% credit)
    "UNVERIFIED_REFERENCE",   # shown as "Semi-Verified Record": real, but its text was not read (court order cites it, official record or web page)
]


class RawCitation(TypedDict):
    id: str
    raw_text: str
    case_name: str
    reporter: Optional[str]
    year: Optional[int]
    court: Optional[str]
    claimed_holding: str
    serial_no: Optional[int]  # row number in the Table of Authorities (or running index when there is none)
    docket: NotRequired[str]        # an unreported case number cited with it ('ITA No. 1234/2006'), or the citation itself when there is no reporter
    decided_on: NotRequired[str]    # ISO date of decision stated in the brief ('dated 11.09.2009')


class VerificationResult(TypedDict):
    citation_id: str
    status: CitationStatus
    confidence: float
    canonical_title: Optional[str]
    canonical_url: Optional[str]
    retrieved_text: Optional[str]
    discrepancy_notes: Optional[str]
    evidence_quote: Optional[str]
    actual_holding: Optional[str]
    source: Literal["CACHE", "LIVE_SCRAPE"]
    court: Optional[str]  # source court/forum of the retrieved judgment (IndianKanoon docsource), if known
    match_basis: Optional[Literal["CITATION", "PARTY_NAMES", "PARTY_YEAR_FORUM"]]  # which search attempt found it
    citation_confirmed: Optional[bool]  # the cited string appears in the judgment's text (None = not checked)
    sources: Optional[list]  # recognised legal databases / tax publishers that also carry the case (Semi-Verified only)
    audit: Optional[dict]  # the Verification Audit: {outcome, reason, title, explanation, paragraph, passage} (src/verifier.make_audit)
    corroboration: Optional[dict]  # a court/tribunal order that cites the authority when the judgment itself was not found
    source_anchor: Optional[dict]  # {"para", "line", "court"}: where in the judgment the quoted words / the supporting passage sit
    diff_html: Optional[str]  # escaped word-level redline (altered / distorted quotes only; never for verbatim, paraphrase or fabricated)
    diff_ops: Optional[list]  # the same redline as [{"op": equal|del|ins, "text"}] for UIs that render elements, not HTML
    judgment_holding_snippet: Optional[str]  # the judgment's own passage beside a paraphrase
    is_direct_quote: Optional[bool]  # the brief put the words in quotation marks
    quote_ratio: Optional[float]  # similarity of the worst-matching quoted span (below 0.40 the anchor is only the closest passage)
    quote_checks: Optional[list]  # per quoted span: quote, ratio, status, anchor, redline
    discrepancy: Optional[dict]  # entity reconciliation: {"kind": "internal"|"external", ...}, see graph.vet_entity
    resolved_citation: Optional[str]  # the citation variant that resolved (an entity may be cited several ways in the brief)
    quotation_accuracy: Optional[str]  # "verbatim" | "paraphrased" | "distorted" for quoted text; None when nothing was quoted


class RetrievalResult(TypedDict):
    found: bool
    canonical_url: Optional[str]
    canonical_title: Optional[str]
    snippet: Optional[str]
    docsource: Optional[str]
    query_used: str
    relaxed: bool
    hit_count: int
    match_basis: Optional[str]
    citation_confirmed: Optional[bool]
    alternatives: List[dict]  # the next-best hits (same parties, other judgments), for header disambiguation


class AuditState(TypedDict):
    document_text: str
    extracted: List[RawCitation]
    verified: List[VerificationResult]
    unresolved: List[str]
    retry_counts: dict
    audit_score: float
    retrievals: Dict[str, RetrievalResult]


class EvalRunReport(TypedDict):
    run_id: str
    total_samples: int
    retrieval_recall_at_1: float
    query_relaxation_rate: float
    hallucination_precision: float
    hallucination_recall: float
    critical_false_negative_rate: float
    faithfulness_score: float
    ratio_misalignment_f1: float
    cache_hit_ratio: float
    avg_latency_ms: float
