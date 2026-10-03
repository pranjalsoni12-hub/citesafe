import type { Verdict, VerdictKind } from "./types";

/** Same weights as the backend (src/graph.py SCORE_WEIGHTS). */
const WEIGHTS: Record<VerdictKind, number> = {
  VERIFIED_GOOD_LAW: 1,
  AUTHENTIC_RECORD: 1,
  UNVERIFIED_REFERENCE: 0.5,
  MISQUOTED_JUDGMENT: 0.25,
  FABRICATED_PRECEDENT: 0,
  EXISTENCE_CONFIRMED: 1,
};

export const SEVERITY: Record<VerdictKind, number> = {
  FABRICATED_PRECEDENT: 0,
  MISQUOTED_JUDGMENT: 1,
  UNVERIFIED_REFERENCE: 1,
  VERIFIED_GOOD_LAW: 2,
  AUTHENTIC_RECORD: 2,
  EXISTENCE_CONFIRMED: 2,
};

/** Integrity score over the citations that have a verdict (100 when there are none). */
export function integrityScore(verdicts: Pick<Verdict, "verdict">[]): number {
  if (verdicts.length === 0) return 100;
  const total = verdicts.reduce((sum, v) => sum + WEIGHTS[v.verdict], 0);
  return Math.round((100 * total) / verdicts.length);
}

export function countVerdicts(verdicts: Pick<Verdict, "verdict">[]) {
  const n = (k: VerdictKind) => verdicts.filter((v) => v.verdict === k).length;
  return {
    verified: n("VERIFIED_GOOD_LAW"),
    authentic: n("AUTHENTIC_RECORD"),
    misquoted: n("MISQUOTED_JUDGMENT"),
    unverified: n("UNVERIFIED_REFERENCE"),
    fabricated: n("FABRICATED_PRECEDENT"),
  };
}
