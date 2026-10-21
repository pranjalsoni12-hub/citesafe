import type { Discrepancy, Verdict, VerdictKind } from "./types";

/** Same weights as the backend (src/graph.py SCORE_WEIGHTS). */
const WEIGHTS: Record<VerdictKind, number> = {
  VERIFIED_GOOD_LAW: 1,
  UNVERIFIED_REFERENCE: 0.5,
  RATIO_UNCONFIRMED: 0.5,
  MISQUOTED_JUDGMENT: 0.25,
  FABRICATED_PRECEDENT: 0,
  EXISTENCE_CONFIRMED: 1,
};

export const SEVERITY: Record<VerdictKind, number> = {
  FABRICATED_PRECEDENT: 0,
  MISQUOTED_JUDGMENT: 1,
  UNVERIFIED_REFERENCE: 1,
  RATIO_UNCONFIRMED: 1,
  VERIFIED_GOOD_LAW: 2,
  EXISTENCE_CONFIRMED: 2,
};

/** A card waiting for counsel: the brief's citation looks like a typo of a court record. */
export function isPending(v: { verdict: VerdictKind; discrepancy?: Discrepancy | null }): boolean {
  return v.verdict === "UNVERIFIED_REFERENCE" && v.discrepancy?.kind === "external";
}

/** Integrity score over the citations that have a verdict (100 when there are none). Every judged further proposition counts too, as on
 * the backend (src/runs.py summarize): an authority cited for two points is two claims the brief makes. */
export function integrityScore(verdicts: (Pick<Verdict, "verdict"> & Partial<Pick<Verdict, "propositions">>)[]): number {
  if (verdicts.length === 0) return 100;
  const judged = verdicts.flatMap((v) => [v.verdict, ...(v.propositions ?? []).flatMap((p) => (p.verdict ? [p.verdict] : []))]);
  const total = judged.reduce((sum, k) => sum + WEIGHTS[k], 0);
  return Math.round((100 * total) / judged.length);
}

export function countVerdicts(verdicts: Pick<Verdict, "verdict" | "discrepancy">[]) {
  const n = (k: VerdictKind) => verdicts.filter((v) => v.verdict === k).length;
  const pending = verdicts.filter(isPending).length;
  return {
    pending,
    verified: n("VERIFIED_GOOD_LAW"),
    misquoted: n("MISQUOTED_JUDGMENT"),
    ratioUnconfirmed: n("RATIO_UNCONFIRMED"),
    unverified: n("UNVERIFIED_REFERENCE") - pending,
    fabricated: n("FABRICATED_PRECEDENT"),
  };
}
