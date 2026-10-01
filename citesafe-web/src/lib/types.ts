export type VerdictKind = "VERIFIED_GOOD_LAW" | "MISQUOTED_JUDGMENT" | "FABRICATED_PRECEDENT";

export interface Verdict {
  verdict: VerdictKind;
  citation: string;
  title: string | null;
  claim: string;
  actual_holding: string | null;
  reason: string;
  url: string | null;
}

export interface VetResponse {
  score: number;
  counts: { verified: number; misquoted: number; fabricated: number };
  verdicts: Verdict[];
  unresolved: string[];
}
