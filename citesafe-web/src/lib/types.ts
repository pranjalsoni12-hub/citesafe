export type VerdictKind =
  | "VERIFIED_GOOD_LAW"
  | "MISQUOTED_JUDGMENT"
  | "RATIO_UNCONFIRMED"
  | "UNVERIFIED_REFERENCE"
  | "FABRICATED_PRECEDENT"
  | "EXISTENCE_CONFIRMED";

export type RunMode = "full" | "existence_only";

export interface DocumentAnalysis {
  document_type: "CATEGORY_A_PLEADING" | "CATEGORY_B_COMPILATION" | null;
  hitl_status: "NONE" | "PAUSED_NEEDS_BRIEF";
  primary_subject_area: string | null;
  total_authorities_detected: number;
}

export interface SourceAnchor {
  para?: number | null;
  line?: number | null;
  court?: string | null;
  /** Unnumbered judgment: the structural heading above the passage (ORDER, JUDGMENT ...). */
  heading?: string | null;
  /** ... or, with no heading either, the passage's place in the document (Near Beginning ... Near Conclusion). */
  relative?: string | null;
}

export interface DiffOp {
  op: "equal" | "del" | "ins";
  text: string;
}

/** An authority the brief cites under more than one citation string (see src/graph.py vet_entity). */
export type Discrepancy =
  | {
      kind: "internal";
      valid: { citation: string; locations: string[] };
      typos: { citation: string; locations: string[] }[];
    }
  | {
      kind: "corrected"; // counsel accepted the court record's citation
      original_citation: string;
      locations: string[];
      verified_citation: string;
      court: string | null;
    }
  | {
      kind: "declined"; // counsel kept the original citation
      cited: string;
      court_records: string | null;
      court: string | null;
      locations: string[];
    }
  | {
      kind: "name"; // a misspelt party name, citation right: informational, nothing is held back
      cited: string;
      cited_name: string;
      suggested_case_name: string;
      suggested_citation: string;
      locations: string[];
    }
  | {
      kind: "external";
      /** "required" while counsel has not yet accepted or kept the citation. */
      action?: "required";
      cited: string;
      brief_cites: string[];
      court_records: string;
      /** "Classic Motors Ltd. v. Maruti Udyog Ltd., 65 (1997) DLT 166": the full citation the court record supports. */
      suggested_citation?: string | null;
      suggested_case_name?: string | null;
      court: string | null;
      locations: string[];
    };

export interface TypoDetails {
  has_typo: boolean;
  original_citation: string | null;
  corrected_citation: string | null;
  note: string;
}

export interface CommentaryLink {
  rank: number;
  source_name: string;
  title: string;
  url: string;
  relevance_type: "DEDICATED_CASE_ANALYSIS" | "DOCTRINAL_COMMENTARY" | "GENERAL_SURVEY";
  badge_label: string;
}

/** The two-badge taxonomy and court analysis derived by the backend from the engine status (src/taxonomy.py). */
export interface Analysis {
  citation_verification: {
    status: "VERIFIED" | "TYPO_CORRECTED" | "FABRICATED_OR_UNINDEXED";
    badge_text: string;
    badge_color: "emerald" | "amber" | "rose";
    tooltip_explanation: string;
    typo_details: TypoDetails;
  };
  substance_verification: {
    status: "PRINCIPLE_MATCHES" | "PRINCIPLE_NOT_FOUND" | "CONTRARY_RULING" | "NOT_ASSESSED";
    badge_text: string;
    badge_color: "emerald" | "amber" | "rose" | "slate";
    tooltip_explanation: string;
  };
  court_analysis: {
    what_counsel_argued: string;
    what_court_actually_held: string | null;
    closest_passage: { text: string | null; paragraph_or_line: string | null };
    diff_analysis: { is_distortion: boolean; summary_of_contrast: string };
  };
  external_resources: {
    official_sources: { indiankanoon_url: string | null; has_official_court_copy: boolean; court_copy_download_url: string | null };
    commentary_and_analysis: CommentaryLink[];
    /** ok | none_found | unavailable; absent when no search service ran. */
    commentary_status?: "ok" | "none_found" | "unavailable";
    suggested_query_terms: string[];
  };
}

export type CaseAssistStatus = "pending" | "found" | "none";

export type RecommendationCardType = "SCENARIO_A_PINPOINT" | "SCENARIO_B_REPLACEMENT" | "OMITTED_COMPANION_PRECEDENT" | "UNPLEADED_GROUND";

/** The Verification Audit of a card (src/verifier.make_audit): why the citation passed or failed, with the paragraph and passage it rests on. */
export interface AuditData {
  outcome: "VERIFIED" | "UNCONFIRMED" | "CONTRARY";
  reason: "ADOPTED" | "COUNSEL_SUBMISSION" | "REJECTED_OR_DISTINGUISHED" | "ABSENT" | "OPPOSITE_RULE";
  title: string;
  explanation: string;
  paragraph: string | null;
  passage: string | null;
}

export interface TargetCitation {
  /** Fully qualified IndianKanoon link (https://indiankanoon.org/doc/{id}/). */
  url?: string;
  case_name: string;
  reporter: string;
  court: string;
  bench_strength?: string;
  pinpoint_paragraph?: string;
}

/** One Case Assist / Fortify suggestion (src/case_assist.py); every card type shares this shape. */
export interface RecommendationCard {
  id: string;
  type: RecommendationCardType;
  is_premium_tier: boolean;
  issue_or_ground_anchor: string;
  framing_reason: string;
  advocate_style_formulation: string;
  target_citation: TargetCitation;
  operative_ratio_excerpt: string;
  ready_to_insert_draft_text: string;
  disclaimer?: string;
  actions: { can_auto_replace: boolean; can_copy: boolean; recalculate_card_id?: string };
  /** Further authorities for the same proposition (collapsible drawer). */
  alternates?: { target_citation: TargetCitation; operative_ratio_excerpt: string; ready_to_insert_draft_text: string; audit_status?: "checked" | "not_checked" }[];
  /** A replacement authority: was its own later treatment checked? */
  audit_status?: "checked" | "not_checked";
}

/** One read-only finding of the document hygiene pass (src/hygiene.py). */
export interface HygieneFinding {
  kind: "ai_artifact" | "placeholder" | "nomenclature" | "statute_format";
  severity: "high" | "medium" | "low";
  text: string;
  location: string | null;
  suggestion: string;
}

/** A further proposition the brief cites the same authority for: its own verdict and later treatment (one authority, one credit). */
export interface Proposition {
  claim: string;
  brief_locations?: string[];
  /** null: not compared (no judgment text was read for this authority). */
  verdict: VerdictKind | null;
  reason?: string | null;
  audit?: AuditData | null;
  source_anchor?: SourceAnchor | null;
  judgment_holding_snippet?: string | null;
  authority_audit?: CitationAuditBlock | null;
  authority_audit_status?: "pending" | "done" | "unavailable" | null;
}

export interface Verdict {
  id: string;
  /** Every OTHER distinct proposition the brief cites this authority for. */
  propositions?: Proposition[];
  /** Later treatment of this citation for the user's proposition, with a nested alternative when it is weakened or dead. */
  authority_audit?: CitationAuditBlock | null;
  authority_audit_status?: "pending" | "done" | "unavailable" | null;
  /** Verification Audit: why this card passed or failed. */
  audit?: AuditData | null;
  /** Case Assist suggestions for a proposition the judgment does not carry. */
  case_assist?: RecommendationCard[];
  /** pending (still searching) | found | none. Present exactly on Ratio Unconfirmed / Principle Not Found cards. */
  case_assist_status?: CaseAssistStatus | null;
  /** The uniform "no authority identified" notice when the status is none. */
  case_assist_notice?: string | null;
  /** Derived two-badge taxonomy, court analysis and the commentary links fetched during verification. */
  analysis?: Analysis | null;
  /** The brief put the words in quotation marks. */
  is_direct_quote?: boolean;
  /** Paragraph and line of the judgment where the quoted words / the supporting passage sit. */
  source_anchor?: SourceAnchor | null;
  /** Word-level redline of an Altered / Distorted quote (React renders these ops as text; diff_html is the escaped HTML twin). */
  diff_ops?: DiffOp[] | null;
  diff_html?: string | null;
  /** Similarity of the worst-matching quoted span; under 0.4 the anchor is only the closest passage. */
  quote_ratio?: number | null;
  /** The judgment's own passage, shown beside a paraphrase. */
  judgment_holding_snippet?: string | null;
  /** The citation as typed in the brief, when counsel accepted the court record's version. */
  original_citation?: string | null;
  /** Internal Discrepancy (a typo elsewhere in the brief) or a Potential Citation Typo awaiting the advocate. */
  discrepancy?: Discrepancy | null;
  /** A Potential Citation Typo: the full citation to offer as "Did you mean ...?". */
  suggested_citation?: string | null;
  serial_no?: number | null;
  match_basis?: "CITATION" | "PARTY_NAMES" | "PARTY_YEAR_FORUM" | null;
  citation_confirmed?: boolean | null;
  vendor_citation?: boolean;
  /** Qualifier such as "Verified via party search (vendor citation not indexed)"; the verdict itself is unchanged. */
  match_note?: string | null;
  /** Where in the brief the citation sits, e.g. "[Brief: Page 4, Line 18]". */
  brief_location?: string | null;
  /** Every place the authority is mentioned ('Mentioned in brief: Page 1, Para 2, Line 4'), first one first. */
  brief_locations?: string[];
  /** Semi-Verified only: other recognised legal sources that carry the case. */
  sources?: ExternalSource[];
  /** Why this status was given: what kind of evidence, and which forums were compared. */
  evidence?: { class: string; match_basis: string | null; cited_forum: string | null; found_forum: string | null; source: string | null; from_cache?: boolean; quotation_accuracy?: "verbatim" | "paraphrased" | "altered" | "distorted" | "unconfirmed" | "reference_only" | null; corroboration?: Corroboration | null };
  verdict: VerdictKind;
  citation: string;
  case_name: string;
  reporter: string | null;
  title: string | null;
  claim: string;
  actual_holding: string | null;
  reason: string;
  url: string | null;
  court: string | null;
}

/** A citation that could not be checked, with enough detail for a human to correct it and retry. */
export interface UnresolvedCitation {
  id: string;
  serial_no?: number | null;
  citation: string;
  name: string;
  case_name: string;
  reporter: string | null;
  claim: string;
  reason: string;
  /** Every citation string the brief uses for this authority. */
  citations_tried?: string[];
  brief_locations?: string[];
}

/** A case cited INSIDE a primary authority's text: recorded with provenance, never verified or scored. */
export interface SecondaryCitation {
  entry_type: "SECONDARY";
  cited_as: string;
  citation: string;
  found_in_primary_case: string;
  page_number: number;
  quoted_context: string;
  role: string;
  status_flag: string;
}

export interface PrimaryAuthority {
  entry_type: "PRIMARY";
  serial_no: number;
  case_name: string;
  citation: string | null;
  court_forum: string | null;
  decision_date: string | null;
  page_found: number[];
  claimed_proposition_summary: string;
  secondary_citations_embedded: SecondaryCitation[];
}

export interface Authorities {
  total_primary_authorities: number;
  total_secondary_citations: number;
  authorities: PrimaryAuthority[];
}

export type VerifyEvent =
  | {
      type: "run_started";
      run_id: string;
      total: number;
      units_charged: number;
      units_left: number | null;
      hierarchy?: "toa" | "flat";
      notes?: string[];
      mode?: RunMode;
      document_type?: string;
    }
  | { type: "needs_brief_context"; message: string; total: number; document_analysis: DocumentAnalysis }
  | { type: "authorities"; data: Authorities }
  | { type: "progress"; current: number; total: number; citation: string; message: string }
  | { type: "citation_resolved"; data: Verdict }
  | { type: "case_assist"; id: string; status: CaseAssistStatus; cards: RecommendationCard[]; notice?: string | null }
  | { type: "authority_audit"; id: string; status: "done" | "unavailable"; block: CitationAuditBlock | null; proposition?: number }
  | ({ type: "fortifier" } & FortifierResult)
  | ({ type: "citation_unresolved" } & UnresolvedCitation)
  | {
      type: "completed";
      run_id: string | null;
      score: number;
      total: number;
      good_law: number;
      misquoted: number;
      fabricated: number;
      unresolved: string[];
      mode?: RunMode;
      confirmed?: number | null;
      hygiene?: HygieneFinding[];
    }
  | { type: "quota_exceeded"; needed: number; available: number; citations: number }
  | { type: "error"; status: number; message: string };

/** What a human can correct before asking for a re-check. */
export interface RecheckValues {
  case_name: string;
  reporter: string;
  claim: string;
}

export type RecheckResponse =
  | { status: "resolved"; data: Verdict; summary: RunSummary | null; units_left?: number | null }
  | { status: "unresolved"; reason: string; name: string };

export interface RunSummary {
  mode?: RunMode;
  confirmed?: number;
  score: number | null;
  /** Typo cards waiting for counsel: the score is withheld and the PDF locked while this is above 0. */
  pending?: number;
  good: number;
  unverified?: number;
  ratio_unconfirmed?: number;
  misquoted: number;
  fabricated: number;
}

export type RunStatus = "running" | "completed" | "failed" | "interrupted";

/** A stored run: the list view omits verdicts/unresolved, the detail view includes them. */
export interface Run {
  run_id: string;
  status: RunStatus;
  created_at: string;
  completed_at: string | null;
  citations_total: number;
  units_charged: number;
  score: number | null;
  domain: string | null;
  title: string;
  counts: { good: number; misquoted: number; fabricated: number; unresolved: number };
  rechecks: number;
  mode?: RunMode;
  verdicts?: Verdict[];
  unresolved?: UnresolvedCitation[];
  summary?: RunSummary | null;
  authorities?: Authorities | null;
  hierarchy?: "toa" | "flat" | null;
  notes?: string[];
  hygiene?: HygieneFinding[];
  fortifier?: FortifierResult | null;
}

export interface User {
  email: string;
  name: string | null;
  is_admin: boolean;
  units_left: number | null; // null = unlimited
  units_total: number | null;
}

export interface Insights {
  welcome: string;
  memories: string[];
  source: "mem0" | "history" | "none";
}

/** A recognised legal database or tax publisher that also carries a case. */
export interface ExternalSource {
  publisher: string;
  domain: string;
  title: string;
  url: string;
}

/** A court or tribunal order on IndianKanoon that cites an authority whose own judgment could not be found. */
export interface Corroboration {
  court: string | null;
  order_title: string;
  decision_date?: string | null;
  url: string;
  link?: string;
  para: number | null;
  line: number | null;
  quote: string | null;
}

/** The text a run was submitted with, numbered like the audit's "Mentioned in brief: Page / Para / Line" references. */
export interface RunSource {
  kind: "brief" | "document";
  /** Saved before page-by-page storage: numbering may not match older Page references. */
  legacy: boolean;
  text: string;
  pages: { page: number | null; paragraphs: { para: number | null; lines: string[] }[] }[];
}

/** A place in the source text, parsed from a card's "Mentioned in brief" reference. `nonce` re-triggers a jump to the same place. */
export interface SourceTarget {
  page?: number;
  para?: number;
  line?: number;
  nonce: number;
}

/** Later treatment of the proposition a draft relies on (src/authority_auditor.py). */
export type TreatmentStatus =
  | "NO_ADVERSE_TREATMENT_FOUND"
  | "CAUTION_DISTINGUISHED"
  | "NOT_BINDING"
  | "PARTIALLY_OVERRULED"
  | "BENCH_CONFLICT"
  | "SUPERSEDED_BY_STATUTE"
  | "OVERRULED"
  | "REVERSED";

export interface AlternativeCase {
  case_name: string;
  citation: string;
  url: string;
  bench_metric: string;
  reason_to_substitute: string;
  /** 'not_checked': this authority's own later-treatment check could not run. */
  audit_status?: "checked" | "not_checked";
}

export interface CitationAuditBlock {
  cited_case: string;
  asserted_proposition: string;
  treatment_status: TreatmentStatus;
  treatment_label: string;
  status_analysis: string;
  safe_to_cite_for: string;
  do_not_cite_for: string;
  better_alternative: AlternativeCase | null;
  citing_judgment?: { case_name: string; citation: string; url: string; court: string; date: string; bench_metric: string; recorded_only?: boolean } | null;
  checked_count: number;
  checked_on: string;
  /** Neutral line from the Static Legislative Registry (an amendment touches the topic, the proposition was not found to rest on the old standard). */
  statutory_note?: string;
  /** Present only on a registry SUPERSEDED_BY_STATUTE block: the amending Act that took the holding away. */
  statutory_override?: {
    act: string;
    act_number: string;
    commencement: string;
    commencement_text?: string;
    sections: string;
    what_changed?: string;
    applies_to?: string;
    issue: string;
    recognised_in: Omit<AlternativeCase, "reason_to_substitute">;
  };
  /** What this status rests on: the later judgments read, and a registry Act only when it bears on this case (or the registry, for a hit). */
  coverage?: string;
  /** Plain English: what the later court held about the cited case, and what that means for the reader's proposition. */
  later_treatment?: { held: string; effect?: string } | null;
}

export interface PremiumFortifierBlock {
  identified_missing_gap: string;
  /** 'not_checked': the supporting authority's later-treatment check could not run. */
  audit_status?: "checked" | "not_checked";
  legal_basis?: string;
  /** Set when a section number the model named was not found in the authority's judgment or the draft (it was dropped). */
  legal_basis_note?: string;
  /** The forum read from the draft's heading, and the statutory prerequisite the ground answers. */
  forum?: string;
  statutory_prerequisite?: string;
  proposition?: string;
  factual_anchor?: string;
  recommended_authority_name: string;
  recommended_authority_citation: string;
  recommended_authority_url: string;
  bench_metric?: string;
  authority_excerpt?: string;
  insertion_point_in_draft: string;
  drafting_format?: "pleading" | "submissions";
  mogha_drafted_block: string;
  disclaimer?: string;
  /** The four parts a busy lawyer reads: what can be strengthened, why it helps, the authority's ratio (verbatim), the proceeding. */
  gap?: string;
  strategic_impact?: string;
  authority_ratio?: string;
  proceeding?: string;
}

export interface FortifierResult {
  status: "found" | "none";
  block?: PremiumFortifierBlock;
  note?: string;
}
