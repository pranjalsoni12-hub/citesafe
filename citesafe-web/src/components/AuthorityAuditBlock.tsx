"use client";

import { ExternalLink } from "lucide-react";
import { cn } from "@/lib/cn";
import { LABELS } from "@/lib/labels";
import type { AlternativeCase, CitationAuditBlock, TreatmentStatus } from "@/lib/types";
import { InfoTip } from "./InfoTip";

/** The holding is dead on the user's point: the proposition itself must change. */
export const DEAD_ON_POINT: TreatmentStatus[] = ["OVERRULED", "SUPERSEDED_BY_STATUTE", "REVERSED"];

const TONE: Record<TreatmentStatus, string> = {
  NO_ADVERSE_TREATMENT_FOUND: "border-emerald-300 bg-emerald-50 text-emerald-800",
  CAUTION_DISTINGUISHED: "border-stone-300 bg-stone-50 text-stone-700",
  NOT_BINDING: "border-stone-300 bg-stone-50 text-stone-700",
  PARTIALLY_OVERRULED: "border-amber-300 bg-amber-50 text-amber-800",
  BENCH_CONFLICT: "border-amber-300 bg-amber-50 text-amber-800",
  SUPERSEDED_BY_STATUTE: "border-red-700 bg-red-600 text-white",
  OVERRULED: "border-red-700 bg-red-600 text-white",
  REVERSED: "border-red-700 bg-red-600 text-white",
};

export function TreatmentBadge({ status, label, className }: { status: TreatmentStatus; label: string; className?: string }) {
  return (
    <span className={cn("inline-block rounded-full border px-2.5 py-0.5 text-xs font-semibold tracking-wide", TONE[status], className)}>{label}</span>
  );
}

function Alternative({ a, dead }: { a: AlternativeCase; dead: boolean }) {
  return (
    <div
      className={cn("mt-4 rounded-lg border border-l-4 border-stone-200 bg-white p-3", dead ? "border-l-red-600" : "border-l-emerald-600")}
      data-testid="better-alternative"
    >
      <p className="text-[11px] font-semibold uppercase tracking-wider text-stone-500">{dead ? "Current law on this point" : "Better alternative"}</p>
      <p className="mt-1 font-medium text-ink">
        {a.case_name}
        {a.citation ? `, ${a.citation}` : ""}
      </p>
      <p className="text-xs text-stone-600">{a.bench_metric}</p>
      <p className="mt-1 text-sm text-stone-700">{a.reason_to_substitute}</p>
      {a.audit_status === "not_checked" && <p className="mt-1 text-xs font-medium text-amber-800" data-testid="not-checked">{LABELS.NOT_CHECKED}</p>}
      {a.url && (
        <a href={a.url} target="_blank" rel="noopener noreferrer" className="mt-1 inline-flex items-center gap-0.5 text-xs font-medium text-ink underline underline-offset-2">
          View on IndianKanoon <ExternalLink size={11} aria-hidden />
        </a>
      )}
    </div>
  );
}

/** A statutory supersession as a record (Amending Act, In force, Provisions, What changed, Applies to), not one long paragraph. */
function OverrideRecord({ o }: { o: NonNullable<CitationAuditBlock["statutory_override"]> }) {
  const rows: [string, string | undefined][] = [
    ["Amending Act", `${o.act}${o.act_number ? ` (${o.act_number})` : ""}`],
    ["In force", o.commencement_text || o.commencement],
    ["Provisions", o.sections],
    ["What changed", o.what_changed],
    ["Applies to", o.applies_to],
  ];
  return (
    <dl className="mt-3 divide-y divide-stone-200 rounded-lg border border-stone-200 bg-white text-sm" data-testid="statutory-override">
      {rows
        .filter(([, value]) => value)
        .map(([k, value]) => (
          <div key={k} className="grid gap-1 px-3 py-2 sm:grid-cols-[8.5rem_1fr]">
            <dt className="text-xs font-semibold uppercase tracking-wider text-stone-500">{k}</dt>
            <dd className="leading-relaxed text-slate-800">{value}</dd>
          </div>
        ))}
    </dl>
  );
}

const NOT_CHECKED = "Later treatment not checked for this citation (time or service limit). Check before citing.";

/** Later treatment of the cited case for the proposition the draft relies on, with the alternative nested inside when it is weakened or dead. */
export function AuthorityAuditBlock({ block, status }: { block?: CitationAuditBlock | null; status?: string | null }) {
  if (!block && status !== "pending" && status !== "unavailable") return null;
  const dead = !!block && DEAD_ON_POINT.includes(block.treatment_status);
  const override = block?.statutory_override?.act ? block.statutory_override : null;
  return (
    <section
      className={cn("mt-4 rounded-xl border p-4 text-sm", dead ? "border-red-200 bg-red-50/40" : "border-stone-200 bg-stone-50/60")}
      data-testid="authority-audit"
    >
      <p className="text-sm font-semibold uppercase tracking-wide text-slate-900">
        Good law status
        <InfoTip term="Good Law Status" />
      </p>
      {!block && status === "pending" && (
        <div className="mt-2" role="status" aria-live="polite">
          <div className="h-3 w-1/2 animate-pulse rounded bg-stone-200" />
          <p className="mt-2 text-xs text-stone-600">Reading later judgments that cite this case…</p>
        </div>
      )}
      {!block && status === "unavailable" && (
        <p className="mt-2 text-sm text-amber-800" data-testid="audit-not-checked">
          {NOT_CHECKED}
        </p>
      )}
      {block && (
        <>
          <TreatmentBadge status={block.treatment_status} label={block.treatment_label} className="mt-2" />
          {override ? <OverrideRecord o={override} /> : <p className="mt-2 leading-relaxed text-slate-800">{block.status_analysis}</p>}
          {block.statutory_note && (
            <p className="mt-2 rounded-lg border border-stone-200 bg-white p-2.5 text-xs leading-relaxed text-stone-700" data-testid="statutory-note">
              <span className="font-semibold text-stone-800">Statutory note: </span>
              {block.statutory_note}
            </p>
          )}
          {block.citing_judgment && block.treatment_status !== "NO_ADVERSE_TREATMENT_FOUND" && (
            <p className="mt-1 text-xs text-stone-600">
              {block.citing_judgment.recorded_only ? "Recorded in" : "Later judgment"}: {block.citing_judgment.case_name}
              {block.citing_judgment.citation ? `, ${block.citing_judgment.citation}` : ""} ({block.citing_judgment.bench_metric}){" "}
              <a href={block.citing_judgment.url} target="_blank" rel="noopener noreferrer" className="underline underline-offset-2">
                open
              </a>
            </p>
          )}
          {block.later_treatment?.held && (
            <div className="mt-2 space-y-1 text-sm leading-relaxed text-slate-800" data-testid="later-treatment">
              <p>
                <span className="font-semibold">What the later court held: </span>
                {block.later_treatment.held}
              </p>
              {block.later_treatment.effect && (
                <p>
                  <span className="font-semibold">What it means for you: </span>
                  {block.later_treatment.effect}
                </p>
              )}
            </div>
          )}
          {(block.safe_to_cite_for || block.do_not_cite_for) && (
            <dl className="mt-3 grid gap-3 sm:grid-cols-2">
              {block.safe_to_cite_for && (
                <div>
                  <dt className="text-[11px] font-semibold uppercase tracking-wider text-emerald-700">Safe to cite for</dt>
                  <dd className="mt-0.5 text-slate-800">{block.safe_to_cite_for}</dd>
                </div>
              )}
              {block.do_not_cite_for && (
                <div>
                  <dt className="text-[11px] font-semibold uppercase tracking-wider text-red-700">Do not cite for</dt>
                  <dd className="mt-0.5 text-slate-800">{block.do_not_cite_for}</dd>
                </div>
              )}
            </dl>
          )}
          {block.better_alternative && <Alternative a={block.better_alternative} dead={dead} />}
          {block.coverage && (
            <p className="mt-3 border-t border-stone-200 pt-2 text-[11px] leading-relaxed text-stone-500" data-testid="audit-coverage">
              {block.coverage}
            </p>
          )}
        </>
      )}
    </section>
  );
}
