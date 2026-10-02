export type VerdictKind = "VERIFIED_GOOD_LAW" | "MISQUOTED_JUDGMENT" | "FABRICATED_PRECEDENT";

export interface Verdict {
  id: string;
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
  citation: string;
  name: string;
  case_name: string;
  reporter: string | null;
  claim: string;
  reason: string;
}

export type VetEvent =
  | { type: "run_started"; run_id: string; total: number; units_charged: number; units_left: number | null }
  | { type: "progress"; current: number; total: number; citation: string; message: string }
  | { type: "citation_resolved"; data: Verdict }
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
  | { status: "resolved"; data: Verdict; summary: RunSummary | null }
  | { status: "unresolved"; reason: string; name: string };

export interface RunSummary {
  score: number;
  good: number;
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
  verdicts?: Verdict[];
  unresolved?: UnresolvedCitation[];
  summary?: RunSummary | null;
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
