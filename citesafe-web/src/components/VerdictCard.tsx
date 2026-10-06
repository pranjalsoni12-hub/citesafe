"use client";

import { useState } from "react";
import { Check, ChevronDown, ExternalLink, OctagonAlert, TriangleAlert } from "lucide-react";
import { cn } from "@/lib/cn";
import { VERDICT_META, VERDICT_STYLE } from "@/lib/content";
import type { Corroboration, RecheckValues, SecondaryCitation, VerdictKind } from "@/lib/types";
import { RecheckPanel } from "./RecheckPanel";

const ICON = {
  VERIFIED_GOOD_LAW: Check,
  MISQUOTED_JUDGMENT: TriangleAlert,
  FABRICATED_PRECEDENT: OctagonAlert,
  EXISTENCE_CONFIRMED: Check,
  AUTHENTIC_RECORD: Check,
  UNVERIFIED_REFERENCE: TriangleAlert,
};

export const JUDICIAL_MENTION = "Judicial Mention / Semi-Verified Record";

/** An amber reference backed by a court or tribunal order that cites it is shown as a Judicial Mention. */
export function corroborationOf(v: { verdict: VerdictKind; evidence?: { corroboration?: Corroboration | null } | null }) {
  return v.verdict === "UNVERIFIED_REFERENCE" ? (v.evidence?.corroboration ?? null) : null;
}

/** 'Mentioned in: Page 1, Para 2, Line 4'; older saved runs stored '[Brief: Page 1, Line 4]'. */
export function cleanLocation(s: string) {
  const body = s.replace(/^\[Brief:\s*|\]$/g, "").replace(/^Mentioned in:\s*/, "").trim();
  return body ? `Mentioned in: ${body}` : "";
}

function Locations({ v }: { v: Pick<CardData, "brief_location" | "brief_locations"> }) {
  const [open, setOpen] = useState(false);
  const all = Array.from(new Set((v.brief_locations?.length ? v.brief_locations : v.brief_location ? [v.brief_location] : []).map(cleanLocation).filter(Boolean)));
  if (!all.length) return null;
  const rest = all.slice(1);
  return (
    <div className="mt-4 font-mono text-[11px] tracking-wide text-stone-500">
      <p>
        {all[0]}
        {rest.length > 0 && (
          <button
            type="button"
            onClick={() => setOpen((o) => !o)}
            aria-expanded={open}
            className="ml-1.5 inline-flex items-center gap-0.5 rounded px-1 text-stone-600 underline-offset-2 hover:underline"
          >
            (+{rest.length} other occurrence{rest.length === 1 ? "" : "s"}
            <ChevronDown size={12} aria-hidden className={cn("transition-transform", open && "rotate-180")} />)
          </button>
        )}
      </p>
      {open && (
        <ul className="mt-1.5 space-y-1 border-l border-stone-200 pl-3">
          {rest.map((r) => (
            <li key={r}>{r.replace(/^Mentioned in:\s*/, "")}</li>
          ))}
        </ul>
      )}
    </div>
  );
}

export function VerdictBadge({ verdict, label }: { verdict: VerdictKind; label?: string }) {
  const Icon = ICON[verdict];
  return (
    <span
      className={cn(
        "inline-flex items-center gap-1 rounded-full border px-3 py-0.5 text-xs font-semibold",
        VERDICT_STYLE[verdict].badge,
      )}
    >
      <Icon size={13} strokeWidth={3} aria-hidden /> {label ?? VERDICT_META[verdict].label}
    </span>
  );
}

const ACCURACY = {
  verbatim: { label: "Verbatim", cls: "badge-green" },
  paraphrased: { label: "Paraphrased", cls: "border-slate-300 bg-slate-100 text-slate-700" },
  distorted: { label: "Distorted", cls: "badge-amber" },
  reference_only: { label: "Reference Only", cls: "border-slate-300 bg-slate-100 text-slate-700" },
} as const;

/** Secondary badge under the status: how faithfully quoted text matches the judgment. Nothing when nothing was quoted. */
export function QuotationBadge({ accuracy }: { accuracy?: string | null }) {
  const a = accuracy && accuracy in ACCURACY ? ACCURACY[accuracy as keyof typeof ACCURACY] : null;
  if (!a) return null;
  return (
    <span className={cn("inline-flex items-center rounded-full border px-2.5 py-0.5 text-[11px] font-medium", a.cls)}>
      Quotation Accuracy: {a.label}
    </span>
  );
}

export interface CardData {
  brief_location?: string | null;
  brief_locations?: string[];
  evidence?: { quotation_accuracy?: string | null; corroboration?: Corroboration | null } | null;
  verdict: VerdictKind;
  serial_no?: number | null;
  match_note?: string | null;
  citation: string;
  case_name?: string;
  reporter?: string | null;
  title: string | null;
  claim: string;
  actual_holding: string | null;
  reason: string;
  url: string | null;
}

function SourceLink({ url, label }: { url: string; label?: string }) {
  return (
    <a
      href={url}
      target="_blank"
      rel="noopener noreferrer"
      className="mt-3 inline-flex items-center gap-1 text-sm font-medium underline underline-offset-2"
    >
      {label ?? "Read the judgment on IndianKanoon"} <ExternalLink size={14} />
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
function EmbeddedCitations({ items }: { items: SecondaryCitation[] }) {
  const [open, setOpen] = useState(false);
  return (
    <div className="mt-4 border-t border-stone-200 pt-3">
      <button
        type="button"
        onClick={() => setOpen((o) => !o)}
        aria-expanded={open}
        className="text-sm font-medium text-stone-700 underline underline-offset-2"
      >
        Cited inside this judgment ({items.length})
      </button>
      {open && (
        <ul className="mt-3 space-y-3">
          {items.map((s, i) => (
            <li key={`${s.citation}-${i}`} className="rounded-lg bg-stone-50 p-3 text-sm">
              <p className="font-medium text-ink">{s.cited_as}</p>
              <p className="text-xs text-stone-600">
                {s.citation} · page {s.page_number} ·{" "}
                <span className="rounded-full bg-stone-200 px-2 py-0.5 font-medium text-stone-700">{s.role}</span>
              </p>
              <p className="mt-1 text-stone-600">{s.quoted_context}</p>
              <p className="mt-1 text-[11px] text-stone-500">
                Recorded from the text, not independently verified, and not counted in the score.
              </p>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

export function VerdictCard({
  v,
  onRecheck,
  embedded,
}: {
  v: CardData;
  /** Citations found inside this judgment (secondary): shown, never verified. */
  embedded?: SecondaryCitation[];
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
        <h3 className="text-lg font-semibold leading-snug">
          {v.serial_no ? <span className="mr-2 text-sm font-normal text-stone-500">Sr. No. {v.serial_no}</span> : null}
          {v.citation}
        </h3>
        <div className="flex flex-col items-end gap-1.5">
          <VerdictBadge verdict={v.verdict} label={corroborationOf(v) ? JUDICIAL_MENTION : undefined} />
          <QuotationBadge accuracy={v.evidence?.quotation_accuracy} />
        </div>
      </div>
      {v.match_note && (
        <p className="mt-2 inline-block rounded-md bg-[#FEF3C7] px-2.5 py-1 text-xs font-medium text-[#B45309]">
          {v.match_note}
        </p>
      )}
      {v.title && v.verdict !== "FABRICATED_PRECEDENT" && (
        <p className="mt-1 text-sm text-stone-500">{v.title}</p>
      )}

      {v.verdict === "FABRICATED_PRECEDENT" && (
        <div className="mt-3 rounded-lg bg-[#FEE2E2] p-4 text-[#B91C1C]">
          <p className="font-semibold">No record of this citation was found.</p>
          <p className="mt-1 text-sm">
            Nothing matched on IndianKanoon, court portals or legal digests. Do not cite it until you have the
            judgment in hand.
          </p>
        </div>
      )}

      {v.verdict !== "FABRICATED_PRECEDENT" && <Locations v={v} />}

      {v.verdict === "MISQUOTED_JUDGMENT" && (
        <div className="mt-2 grid overflow-hidden rounded-lg border border-stone-200 sm:grid-cols-2">
          <div className="bg-[#FEF3C7]/70 p-5">
            <p className="text-[11px] font-semibold uppercase tracking-wider text-[#B45309]">Claimed in Brief</p>
            <p className="mt-2 text-sm italic leading-relaxed">“{v.claim}”</p>
          </div>
          <div className="border-t border-stone-200 bg-white p-5 sm:border-l sm:border-t-0">
            <p className="text-[11px] font-semibold uppercase tracking-wider text-stone-500">Actual Ratio Decidendi</p>
            <p className="mt-2 text-sm leading-relaxed">{v.actual_holding || v.reason}</p>
            {v.url && <SourceLink url={v.url} />}
          </div>
        </div>
      )}

      {v.verdict === "VERIFIED_GOOD_LAW" && (
        <p className="mt-2 text-sm">
          <span className="font-medium">Claimed:</span> {v.claim}
        </p>
      )}

      {v.verdict !== "FABRICATED_PRECEDENT" && !(v.verdict === "MISQUOTED_JUDGMENT" && !v.actual_holding) && <Reason text={v.reason} />}
      {(v.verdict === "VERIFIED_GOOD_LAW" || v.verdict === "EXISTENCE_CONFIRMED") && v.url && <SourceLink url={v.url} />}
      {v.verdict === "AUTHENTIC_RECORD" && v.url && <SourceLink url={v.url} label="View the official record" />}
      {corroborationOf(v) && (
        <p className="mt-3 rounded-lg bg-stone-50 p-3 text-sm leading-relaxed">
          <span className="font-medium">Corroborated in:</span>{" "}
          {[corroborationOf(v)!.court, corroborationOf(v)!.para ? `Para ${corroborationOf(v)!.para}` : "", corroborationOf(v)!.line ? `Line ${corroborationOf(v)!.line}` : ""].filter(Boolean).join(", ")}
          {corroborationOf(v)!.quote ? <>: <span className="italic">“{corroborationOf(v)!.quote}”</span></> : null}
          <SourceLink url={corroborationOf(v)!.url} label="View the citing order on IndianKanoon" />
        </p>
      )}
      {v.verdict === "UNVERIFIED_REFERENCE" && v.url && !corroborationOf(v) && <SourceLink url={v.url} label="View the source it was found on" />}

      {embedded && embedded.length > 0 && <EmbeddedCitations items={embedded} />}

      {onRecheck && v.verdict !== "VERIFIED_GOOD_LAW" && v.verdict !== "AUTHENTIC_RECORD" && v.verdict !== "EXISTENCE_CONFIRMED" && (
        <RecheckPanel
          initial={{ case_name: v.case_name ?? "", reporter: v.reporter ?? "", claim: v.claim }}
          prompt={
            v.verdict === "FABRICATED_PRECEDENT"
              ? "Nothing matched. If the case name or citation has a typo, correct it and verify again."
              : v.verdict === "UNVERIFIED_REFERENCE"
                ? "Only non-official sources mention this. Correct the case name or citation if there is a typo, then verify again."
                : "Check that the case, citation and claim below are what your brief actually says, fix any slip, and verify again."
          }
          onVerify={onRecheck}
        />
      )}
    </article>
  );
}
