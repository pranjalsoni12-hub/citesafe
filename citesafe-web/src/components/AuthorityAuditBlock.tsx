"use client";

import { ExternalLink } from "lucide-react";
import { cn } from "@/lib/cn";
import type { AlternativeCase, CitationAuditBlock, TreatmentStatus } from "@/lib/types";

const TONE: Record<TreatmentStatus, string> = {
  NO_ADVERSE_TREATMENT_FOUND: "border-emerald-300 bg-emerald-50 text-emerald-800",
  CAUTION_DISTINGUISHED: "border-stone-300 bg-stone-50 text-stone-700",
  NOT_BINDING: "border-stone-300 bg-stone-50 text-stone-700",
  PARTIALLY_OVERRULED: "border-amber-300 bg-amber-50 text-amber-800",
  BENCH_CONFLICT: "border-amber-300 bg-amber-50 text-amber-800",
  SUPERSEDED_BY_STATUTE: "border-red-700 bg-red-600 text-white",
  OVERRULED: "border-rose-300 bg-rose-50 text-rose-800",
  REVERSED: "border-rose-300 bg-rose-50 text-rose-800",
};

function Alternative({ a, dead }: { a: AlternativeCase; dead: boolean }) {
  return (
    <div className="mt-3 rounded-lg border border-stone-200 bg-white p-3" data-testid="better-alternative">
      <p className="text-[11px] font-semibold uppercase tracking-wider text-stone-500">{dead ? "Current law on this point" : "Better alternative"}</p>
      <p className="mt-1 font-medium text-ink">
        {a.case_name}
        {a.citation ? `, ${a.citation}` : ""}
      </p>
      <p className="text-xs text-stone-600">{a.bench_metric}</p>
      <p className="mt-1 text-sm text-stone-700">{a.reason_to_substitute}</p>
      {a.url && (
        <a href={a.url} target="_blank" rel="noopener noreferrer" className="mt-1 inline-flex items-center gap-0.5 text-xs font-medium text-ink underline underline-offset-2">
          View on IndianKanoon <ExternalLink size={11} aria-hidden />
        </a>
      )}
    </div>
  );
}

/** Later treatment of the cited case for the proposition the draft relies on, with the alternative nested inside when it is weakened or dead. */
export function AuthorityAuditBlock({ block, status }: { block?: CitationAuditBlock | null; status?: string | null }) {
  if (!block && status !== "pending" && status !== "unavailable") return null;
  return (
    <section className="mt-4 rounded-xl border border-stone-200 bg-stone-50/60 p-4 text-sm" data-testid="authority-audit">
      <p className="text-sm font-semibold uppercase tracking-wide text-slate-900">Good law status</p>
      {!block && status === "pending" && (
        <div className="mt-2" role="status" aria-live="polite">
          <div className="h-3 w-1/2 animate-pulse rounded bg-stone-200" />
          <p className="mt-2 text-xs text-stone-600">Reading later judgments that cite this case…</p>
        </div>
      )}
      {!block && status === "unavailable" && (
        <p className="mt-2 text-sm text-amber-800" data-testid="audit-not-checked">
          Later treatment not checked for this citation (time or service limit). Check before citing.
        </p>
      )}
      {block && (
        <>
          <span className={cn("mt-2 inline-block rounded-full border px-2.5 py-0.5 text-xs font-semibold", TONE[block.treatment_status])}>
            {block.treatment_label}
          </span>
          <p className="mt-2 leading-relaxed text-slate-800">{block.status_analysis}</p>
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
          {(block.safe_to_cite_for || block.do_not_cite_for) && (
            <dl className="mt-2 grid gap-1 sm:grid-cols-2">
              {block.safe_to_cite_for && (
                <div>
                  <dt className="text-[11px] font-semibold uppercase tracking-wider text-emerald-700">Safe to cite for</dt>
                  <dd className="text-slate-800">{block.safe_to_cite_for}</dd>
                </div>
              )}
              {block.do_not_cite_for && (
                <div>
                  <dt className="text-[11px] font-semibold uppercase tracking-wider text-rose-700">Do not cite for</dt>
                  <dd className="text-slate-800">{block.do_not_cite_for}</dd>
                </div>
              )}
            </dl>
          )}
          {block.better_alternative && (
            <Alternative a={block.better_alternative} dead={["OVERRULED", "SUPERSEDED_BY_STATUTE", "REVERSED"].includes(block.treatment_status)} />
          )}
        </>
      )}
    </section>
  );
}
