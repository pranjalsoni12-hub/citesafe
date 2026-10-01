"use client";

import { useState } from "react";
import { Check, ExternalLink, OctagonAlert, TriangleAlert } from "lucide-react";
import { cn } from "@/lib/cn";
import { VERDICT_META, VERDICT_STYLE } from "@/lib/content";
import type { RecheckValues, VerdictKind } from "@/lib/types";
import { RecheckPanel } from "./RecheckPanel";

const ICON = { VERIFIED_GOOD_LAW: Check, MISQUOTED_JUDGMENT: TriangleAlert, FABRICATED_PRECEDENT: OctagonAlert };

export function VerdictBadge({ verdict }: { verdict: VerdictKind }) {
  const Icon = ICON[verdict];
  return (
    <span
      className={cn(
        "inline-flex items-center gap-1 rounded-full border px-3 py-0.5 text-xs font-semibold",
        VERDICT_STYLE[verdict].badge,
      )}
    >
      <Icon size={13} strokeWidth={3} aria-hidden /> {VERDICT_META[verdict].label}
    </span>
  );
}

export interface CardData {
  verdict: VerdictKind;
  citation: string;
  case_name?: string;
  reporter?: string | null;
  title: string | null;
  claim: string;
  actual_holding: string | null;
  reason: string;
  url: string | null;
}

function SourceLink({ url }: { url: string }) {
  return (
    <a
      href={url}
      target="_blank"
      rel="noopener noreferrer"
      className="mt-3 inline-flex items-center gap-1 text-sm font-medium underline underline-offset-2"
    >
      Read the judgment on IndianKanoon <ExternalLink size={14} />
    </a>
  );
}

/** Reasons can run long: show two lines, expand on demand. */
function Reason({ text }: { text: string }) {
  const [open, setOpen] = useState(false);
  const long = text.length > 160;
  return (
    <div className="mt-2 text-sm text-stone-700">
      <p className={cn(long && !open && "line-clamp-2")}>{text}</p>
      {long && (
        <button type="button" onClick={() => setOpen((o) => !o)} className="mt-1 text-xs font-medium underline">
          {open ? "Show less" : "Show more"}
        </button>
      )}
    </div>
  );
}

/** One verdict. All values render as plain React text, never as HTML. */
export function VerdictCard({
  v,
  onRecheck,
}: {
  v: CardData;
  /** When given, flagged cards offer "check and verify again". Resolves to an error message or null. */
  onRecheck?: (values: RecheckValues) => Promise<string | null>;
}) {
  return (
    <article
      className={cn(
        "rounded-xl border border-stone-200 border-l-4 bg-white p-5 shadow-sm transition-[transform,box-shadow] hover:-translate-y-0.5 hover:shadow-md",
        VERDICT_STYLE[v.verdict].bar,
      )}
    >
      <div className="flex flex-wrap items-start justify-between gap-2">
        <h3 className="text-lg font-semibold leading-snug">{v.citation}</h3>
        <VerdictBadge verdict={v.verdict} />
      </div>
      {v.title && v.verdict !== "FABRICATED_PRECEDENT" && (
        <p className="mt-1 text-sm text-stone-500">{v.title}</p>
      )}

      {v.verdict === "FABRICATED_PRECEDENT" && (
        <div className="mt-3 rounded-lg bg-[#FEE2E2] p-4 text-[#B91C1C]">
          <p className="font-semibold">No record of this citation exists on IndianKanoon.</p>
          <p className="mt-1 text-sm">No matching judgment was found. Do not cite it until you have the judgment in hand.</p>
        </div>
      )}

      {v.verdict === "MISQUOTED_JUDGMENT" && (
        <div className="mt-3 grid overflow-hidden rounded-lg border border-stone-200 sm:grid-cols-2">
          <div className="bg-[#FEF3C7]/70 p-4">
            <p className="text-[11px] font-semibold uppercase tracking-wider text-[#B45309]">Claimed in Brief</p>
            <p className="mt-1 text-sm italic">“{v.claim}”</p>
          </div>
          <div className="bg-white p-4 sm:border-l sm:border-stone-200">
            <p className="text-[11px] font-semibold uppercase tracking-wider text-stone-500">Actual Judicial Holding</p>
            <p className="mt-1 text-sm">{v.actual_holding ?? "The judgment does not support the claim."}</p>
            {v.url && <SourceLink url={v.url} />}
          </div>
        </div>
      )}

      {v.verdict === "VERIFIED_GOOD_LAW" && (
        <p className="mt-2 text-sm">
          <span className="font-medium">Claimed:</span> {v.claim}
        </p>
      )}

      {v.verdict !== "FABRICATED_PRECEDENT" && <Reason text={v.reason} />}
      {v.verdict === "VERIFIED_GOOD_LAW" && v.url && <SourceLink url={v.url} />}

      {onRecheck && v.verdict !== "VERIFIED_GOOD_LAW" && (
        <RecheckPanel
          initial={{ case_name: v.case_name ?? "", reporter: v.reporter ?? "", claim: v.claim }}
          prompt={
            v.verdict === "FABRICATED_PRECEDENT"
              ? "Nothing matched. If the case name or citation has a typo, correct it and verify again."
              : "Check that the case, citation and claim below are what your brief actually says, fix any slip, and verify again."
          }
          onVerify={onRecheck}
        />
      )}
    </article>
  );
}
