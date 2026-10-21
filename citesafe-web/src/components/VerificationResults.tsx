"use client";

import { motion } from "framer-motion";
import { FileDown, LoaderCircle, TriangleAlert } from "lucide-react";
import { cn } from "@/lib/cn";
import { AMBER_TONE, VERDICT_STYLE, verdictMeta, verdictStyle } from "@/lib/content";
import { countVerdicts, integrityScore, SEVERITY } from "@/lib/score";
import { FortifierBlock } from "./FortifierBlock";
import { HygienePanel } from "./HygienePanel";
import type { Authorities, FortifierResult, HygieneFinding, RecheckValues, RunMode, UnresolvedCitation, Verdict, VerdictKind } from "@/lib/types";
import { InfoTip } from "./InfoTip";
import { RecheckPanel } from "./RecheckPanel";
import { ScoreGauge } from "./ScoreGauge";
import { VerdictCard } from "./VerdictCard";

const item = { hidden: { opacity: 0, y: 10 }, show: { opacity: 1, y: 0, transition: { duration: 0.3 } } };

const LOCKED = "Resolve pending citation typos to unlock export";

const REASON_HELP: Record<string, string> = {
  "IndianKanoon lookup failed": "The court-records lookup failed",
  "AI verification failed": "The AI check failed",
  "Unexpected error": "An unexpected error occurred",
  "Could not confirm: check this citation":
    "Not found in public court records. This is not proof it does not exist (vendor reporters are often not indexed): check it",
};

/**
 * Results of a verification run. Cards arrive while `finished` is false (shown in arrival order); once finished
 * the score appears and cards are listed most serious first.
 */
export function VerificationResults({
  verdicts,
  unresolved,
  finished,
  onRecheck,
  onRecheckUnresolved,
  onKeepOriginal,
  onExport,
  exporting = false,
  authorities = null,
  hygiene = [],
  fortifier = null,
  mode = "full",
}: {
  verdicts: Verdict[];
  unresolved: UnresolvedCitation[];
  finished: boolean;
  onRecheck: (id: string, values: RecheckValues) => Promise<string | null>;
  onRecheckUnresolved: (id: string, values: RecheckValues) => Promise<string | null>;
  /** Keep Original Citation on a typo card (verbatim lookup, 1 draft). */
  onKeepOriginal: (id: string, values: RecheckValues) => Promise<string | null>;
  /** When given (a finished, saved run), shows the "Export Verified PDF Report" button. */
  onExport?: () => void;
  exporting?: boolean;
  /** Parsed structure of the brief: supplies the citations found inside each primary authority. */
  authorities?: Authorities | null;
  /** Read-only hygiene findings about the brief itself. */
  hygiene?: HygieneFinding[];
  /** Premium Fortifier result for the whole draft (shown last). */
  fortifier?: FortifierResult | null;
  /** "existence_only": the authorities were only checked for existence (no brief), so there is no score. */
  mode?: RunMode;
}) {
  const counts = countVerdicts(verdicts.filter((v) => v.verdict !== "EXISTENCE_CONFIRMED"));
  // declining safety; Semi-Verified only when there is one; Fabricated always shown (0 is proof worth showing)
  const pending = counts.pending;
  const counters: { kind: VerdictKind | "PENDING"; n: number }[] = [
    { kind: "VERIFIED_GOOD_LAW", n: counts.verified },
    ...(pending ? [{ kind: "PENDING" as const, n: pending }] : []),
    ...(counts.unverified ? [{ kind: "UNVERIFIED_REFERENCE" as const, n: counts.unverified }] : []),
    ...(counts.ratioUnconfirmed ? [{ kind: "RATIO_UNCONFIRMED" as const, n: counts.ratioUnconfirmed }] : []),
    { kind: "MISQUOTED_JUDGMENT", n: counts.misquoted },
    { kind: "FABRICATED_PRECEDENT", n: counts.fabricated },
  ];
  const ordered = finished
    ? [...verdicts].sort((a, b) => SEVERITY[a.verdict] - SEVERITY[b.verdict])
    : verdicts;
  const total = verdicts.length + unresolved.length;
  const nothingChecked = verdicts.length === 0 && unresolved.length > 0;
  const embeddedBySerial = new Map(
    (authorities?.authorities ?? []).map((a) => [a.serial_no, a.secondary_citations_embedded]),
  );

  if (!finished && total === 0) return null;

  return (
    <section aria-label="Verification results" className="mt-8 space-y-6">
      {finished && mode === "existence_only" && (
        <div className="border-y border-stone-200 py-8">
          <h2 className="text-xl font-semibold">Citation Existence Check</h2>
          <p className="mt-1 text-sm text-stone-500">
            {verdicts.length} of {total} authorit{total === 1 ? "y" : "ies"} confirmed. No score:
            propositions were not evaluated because no brief was supplied.
          </p>
          {onExport && (
            <button
              type="button"
              onClick={onExport}
              disabled={exporting}
              className="mt-4 inline-flex items-center gap-2 rounded-full bg-[#111] px-5 py-2.5 text-sm font-medium text-white transition-transform hover:-translate-y-0.5 disabled:opacity-60"
            >
              {exporting ? <LoaderCircle size={16} className="animate-spin" /> : <FileDown size={16} aria-hidden />}
              Export Existence Report (PDF)
            </button>
          )}
          <div className="mt-4 grid grid-cols-2 gap-3">
            <div className={cn("rounded-xl p-3 text-center", VERDICT_STYLE.EXISTENCE_CONFIRMED.bg)}>
              <p className={cn("font-serif text-2xl", VERDICT_STYLE.EXISTENCE_CONFIRMED.text)}>{verdicts.length}</p>
              <p className={cn("text-[11px] font-semibold", VERDICT_STYLE.EXISTENCE_CONFIRMED.text)}>Exist on IndianKanoon</p>
            </div>
            <div className={cn("rounded-xl p-3 text-center", AMBER_TONE.bg)}>
              <p className={cn("font-serif text-2xl", AMBER_TONE.text)}>{unresolved.length}</p>
              <p className={cn("text-[11px] font-semibold", AMBER_TONE.text)}>Could not confirm</p>
            </div>
          </div>
        </div>
      )}

      {finished && mode !== "existence_only" && (
        <div className="border-y border-stone-200 py-8">
          <div className="flex flex-col items-center gap-6 sm:flex-row">
            <ScoreGauge score={pending || nothingChecked ? null : integrityScore(verdicts)} label={nothingChecked ? "Not Scored" : undefined} />
            <div className="w-full flex-1">
              <h2 className="text-xl font-semibold">Citation Integrity Score</h2>
              <p className="mt-1 text-sm text-stone-500">
                {total === 0
                  ? "No citations were detected in this text."
                  : nothingChecked
                    ? "No citation could be checked, so there is no score. Verify the citations listed below again."
                    : pending
                    ? `Score pending: ${pending} citation${pending === 1 ? " needs" : "s need"} your decision (possible citation typo).`
                    : `Based on ${verdicts.length} of ${total} citation${total === 1 ? "" : "s"} checked.`}
              </p>
              {onExport && (
                // the wrapper carries the tooltip: browsers do not always show a title on a disabled button
                <span className="mt-4 inline-block" title={pending ? LOCKED : undefined}>
                  <button
                    type="button"
                    onClick={onExport}
                    disabled={exporting || pending > 0}
                    aria-describedby={pending ? "export-locked" : undefined}
                    className="inline-flex items-center gap-2 rounded-full bg-[#111] px-5 py-2.5 text-sm font-medium text-white transition-transform hover:-translate-y-0.5 disabled:translate-y-0 disabled:cursor-not-allowed disabled:bg-stone-300 disabled:text-stone-500 disabled:hover:translate-y-0"
                  >
                    {exporting ? <LoaderCircle size={16} className="animate-spin" /> : <FileDown size={16} aria-hidden />}
                    Export Verified PDF Report
                  </button>
                </span>
              )}
              {onExport && pending > 0 && (
                <p id="export-locked" className="mt-2 text-xs text-[#B45309]">
                  {LOCKED}.
                </p>
              )}
              <div className="mt-4 grid grid-cols-2 gap-3 sm:grid-cols-4 lg:grid-cols-4">
                {counters.map(({ kind, n }) => {
                  const style = kind === "PENDING" ? AMBER_TONE : verdictStyle(kind);
                  return (
                    <div key={kind} className={cn("rounded-xl p-3 text-center", style.bg)}>
                      <p className={cn("font-serif text-2xl", style.text)}>{n}</p>
                      <p className={cn("text-[11px] font-semibold leading-tight", style.text)}>
                        {kind === "PENDING" ? "Action Required" : verdictMeta(kind).label}
                        {kind !== "PENDING" && <InfoTip term={verdictMeta(kind).label} />}
                      </p>
                    </div>
                  );
                })}
              </div>
            </div>
          </div>
        </div>
      )}

      {unresolved.length > 0 && (
        <div role="alert" className="rounded-xl border border-[#FCD34D] bg-[#FEF3C7] p-4 text-sm">
          <div className="flex gap-3">
            <TriangleAlert className="mt-0.5 shrink-0 text-[#B45309]" size={18} />
            <div className="min-w-0 flex-1">
              <p className="font-semibold text-[#B45309]">
                {unresolved.length} citation{unresolved.length === 1 ? "" : "s"} could not be checked
              </p>
              <p className="mt-1">
                These have no verdict and are not counted in the score. Check the details and verify them again.
              </p>
              <ul className="mt-3 space-y-3">
                {unresolved.map((u) => (
                  <li key={u.id} className="rounded-lg bg-white/70 p-3">
                    <p className="font-medium">{u.name}</p>
                    <p className="text-xs text-stone-600">{REASON_HELP[u.reason] ?? u.reason}</p>
                    <RecheckPanel
                      initial={{ case_name: u.case_name, reporter: u.reporter ?? "", claim: u.claim }}
                      prompt="Check the case name, citation and claim, then verify again."
                      onVerify={(values) => onRecheckUnresolved(u.id, values)}
                    />
                  </li>
                ))}
              </ul>
            </div>
          </div>
        </div>
      )}

      {ordered.length > 0 && (
        <>
          {finished && <p className="text-sm text-stone-500">Most serious findings are listed first.</p>}
          <div className="space-y-4">
            {ordered.map((v) => (
              <motion.div key={v.id} variants={item} initial="hidden" animate="show" layout="position">
                <VerdictCard
                  v={v}
                  onRecheck={(values) => onRecheck(v.id, values)}
                  onKeepOriginal={(values) => onKeepOriginal(v.id, values)}
                  embedded={v.serial_no ? embeddedBySerial.get(v.serial_no) : undefined}
                />
              </motion.div>
            ))}
          </div>
        </>
      )}

      {finished && <HygienePanel findings={hygiene} />}

      {finished && <FortifierBlock result={fortifier} />}
    </section>
  );
}
