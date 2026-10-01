export type VerdictKind = "VERIFIED_GOOD_LAW" | "MISQUOTED_JUDGMENT" | "FABRICATED_PRECEDENT";

export interface Verdict {
  verdict: VerdictKind;
  citation: string;
  case_name: string;
  reporter: string | null;
  title: string | null;
  claim: string;
  actual_holding: string | null;
  reason: string;
  url: string | null;
}

/** Response of the non-streaming /api/vet endpoint. */
export interface VetResponse {
  score: number;
  counts: { verified: number; misquoted: number; fabricated: number };
  verdicts: Verdict[];
  unresolved: string[];
}

/** A citation that could not be checked, with enough detail for a human to correct it and retry. */
export interface UnresolvedCitation {
  citation: string;
  name: string;
  case_name: string;
  reporter: string | null;
  claim: string;
  reason: string;
}

export type VetEvent =
  | { type: "progress"; current: number; total: number; citation: string; message: string }
  | { type: "citation_resolved"; data: Verdict }
  | ({ type: "citation_unresolved" } & UnresolvedCitation)
  | {
      type: "completed";
      score: number;
      total: number;
      good_law: number;
      misquoted: number;
      fabricated: number;
      unresolved: string[];
    }
  | { type: "error"; status: number; message: string };

/** What a human can correct before asking for a re-check. */
export interface RecheckValues {
  case_name: string;
  reporter: string;
  claim: string;
}

export type RecheckResponse =
  | { status: "resolved"; data: Verdict }
  | { status: "unresolved"; reason: string; name: string };
