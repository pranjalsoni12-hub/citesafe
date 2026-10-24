"use client";

import { parseLocation, useOpenSource } from "@/components/SourcePanel";
import { AuthorityAuditBlock, DEAD_ON_POINT, TreatmentBadge } from "@/components/AuthorityAuditBlock";
import { CaseAssistBlock } from "@/components/RecommendationCard";
import { useState } from "react";
import { Check, ChevronDown, CircleHelp, ExternalLink, OctagonAlert, TriangleAlert } from "lucide-react";
import { cn } from "@/lib/cn";
import { verdictMeta, verdictStyle } from "@/lib/content";
import { isPending } from "@/lib/score";
import type { Analysis, AuditData, CitationAuditBlock as CitationAuditBlockData, RecommendationCard as RecommendationCardData, CommentaryLink, Corroboration, Discrepancy, DiffOp, ExternalSource, Proposition, SourceAnchor, RecheckValues, SecondaryCitation, VerdictKind } from "@/lib/types";
import { InfoTip } from "./InfoTip";
import { QuoteDiffCard } from "./QuoteDiffCard";
import { RecheckPanel } from "./RecheckPanel";

const RATIO_UNCONFIRMED_NOTICE =
  "Citation confirmed in official records, but the asserted legal proposition could not be verified in the court's holding. Pinpoint verification required.";

const ICON = {
  VERIFIED_GOOD_LAW: Check,
  MISQUOTED_JUDGMENT: TriangleAlert,
  RATIO_UNCONFIRMED: CircleHelp,
  FABRICATED_PRECEDENT: OctagonAlert,
  EXISTENCE_CONFIRMED: Check,
  UNVERIFIED_REFERENCE: TriangleAlert,
};

/** An amber reference backed by a court or tribunal order that cites it is shown as a Judicial Mention. */
export function corroborationOf(v: { verdict: VerdictKind; evidence?: { corroboration?: Corroboration | null } | null }) {
  return v.verdict === "UNVERIFIED_REFERENCE" ? (v.evidence?.corroboration ?? null) : null;
}

/** 'Mentioned in brief: Page 1, Para 2, Line 4' (a place in the advocate's own draft); older saved runs stored '[Brief: Page 1, Line 4]'. */
export function cleanLocation(s: string) {
  const body = s.replace(/^\s*(?:\[Brief:\s*|Mentioned\s+in\w*(?:\s+brief)?\s*:?\s*)|\]\s*$/g, "").replace(/[\s|]+$/, "").trim();
  return body ? `Mentioned in brief: ${body}` : "";
}

export const SEMI_CAUTION =
  "Found across multiple legal databases and judicial orders. As the full standalone judgment transcript could not be directly retrieved from public court records, verify the exact ratio before final submission.";

/** The primary judicial reference, shown on the card face: which order cites the authority, where, and how. */
function MentionedIn({ c }: { c: Corroboration }) {
  const meta = [c.court, c.decision_date].filter(Boolean).join(", ");
  return (
    <div className="mt-3 space-y-1.5 rounded-lg bg-stone-50 p-3 text-sm leading-relaxed">
      <p>
        <span className="font-medium">Cited in order:</span> {c.order_title}
        {meta ? ` (${meta})` : ""}
      </p>
      {c.para ? (
        <p>
          <span className="font-medium">Location:</span> Para {c.para}
        </p>
      ) : null}
      {c.quote ? (
        <p>
          <span className="font-medium">Context:</span> <span className="italic">“{c.quote}”</span>
        </p>
      ) : null}
      <SourceLink url={c.link ?? c.url} label={`Read Judgment Excerpt on IndianKanoon${c.para ? ` (Para ${c.para})` : ""}`} />
    </div>
  );
}

function AlsoFoundIn({ sources }: { sources: ExternalSource[] }) {
  const [open, setOpen] = useState(false);
  if (!sources.length) return null;
  return (
    <div className="mt-3 text-sm">
      <button
        type="button"
        onClick={() => setOpen((o) => !o)}
        aria-expanded={open}
        className="inline-flex items-center gap-1 font-medium text-stone-700 hover:underline"
      >
        Also found in other legal sources ({sources.length})
        <ChevronDown size={14} aria-hidden className={cn("transition-transform", open && "rotate-180")} />
      </button>
      {open && (
        <ul className="mt-2 space-y-2">
          {sources.map((s) => (
            <li key={s.url} className="flex items-start gap-2">
              <span className="mt-0.5 shrink-0 rounded-full border border-sky-300 bg-sky-50 px-2 py-0.5 text-[11px] font-semibold text-sky-800">
                {s.publisher}
              </span>
              <a href={s.url} target="_blank" rel="noopener noreferrer" className="inline-flex items-start gap-1 underline underline-offset-2">
                {s.title || s.domain} <ExternalLink size={13} className="mt-1 shrink-0" aria-hidden />
              </a>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

/** One "Mentioned in brief" reference: a button that opens the original brief at that place when the page provides one, else plain text. */
function LocationRef({ text }: { text: string }) {
  const openSource = useOpenSource();
  const place = parseLocation(text);
  const shown = text.replace(/^Mentioned in(?: brief)?:\s*/, "");
  if (!openSource || !place) return <>{text}</>;
  const prefix = text.startsWith("Mentioned in brief:") ? "Mentioned in brief: " : "";
  return (
    <>
      {prefix}
      <button
        type="button"
        onClick={() => openSource(place)}
        title="Show this place in the original brief"
        className="font-mono underline decoration-dotted underline-offset-2 hover:text-ink"
      >
        {shown}
      </button>
    </>
  );
}

function Locations({ v, compact = false }: { v: Pick<CardData, "brief_location" | "brief_locations">; compact?: boolean }) {
  const [open, setOpen] = useState(false);
  const all = Array.from(new Set((v.brief_locations?.length ? v.brief_locations : v.brief_location ? [v.brief_location] : []).map(cleanLocation).filter(Boolean)));
  if (!all.length) return null;
  const rest = all.slice(1);
  return (
    <div className={cn("font-mono text-[11px] tracking-wide text-stone-500", compact ? "" : "mt-4")}>
      <p>
        <LocationRef text={all[0]} />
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
            <li key={r}>
              <LocationRef text={r.replace(/^Mentioned in(?: brief)?:\s*/, "")} />
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

/** BLOCK 1 of a card: what the brief claims, with its place in the brief as a link in the header row. */
function ClaimBlock({ v }: { v: CardData }) {
  return (
    <div className="mt-4" data-testid="block-claimed">
      <div className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1">
        <p className="text-sm font-semibold uppercase tracking-wide text-slate-900">Claimed in brief</p>
        <Locations v={v} compact />
      </div>
      <p className="mt-1.5 text-sm leading-relaxed text-slate-800">{v.claim}</p>
    </div>
  );
}

/** BLOCK 2 of a card: the Verification Audit, WHY the citation passed or failed, with the paragraph and passage it rests on. */
function AuditBlock({ v, showPassage = true }: { v: CardData; showPassage?: boolean }) {
  const a = v.audit;
  if (!a) return null;
  const tone = a.outcome === "VERIFIED" ? "text-[#15803D]" : a.outcome === "CONTRARY" ? "text-[#BE123C]" : "text-[#92400E]";
  return (
    <div className="mt-4" data-testid="block-audit">
      <p className="text-sm font-semibold uppercase tracking-wide text-slate-900">
        Verification audit
        <InfoTip term="Verification Audit" />
      </p>
      <p className={cn("mt-1.5 text-sm font-semibold", tone)} data-testid="audit-title">
        {a.title}
      </p>
      <p className="mt-1 text-sm leading-relaxed text-slate-800" data-testid="audit-explanation">
        {a.explanation}
        {a.paragraph && a.outcome === "VERIFIED" ? ` (${a.paragraph})` : ""}
      </p>
      {showPassage && a.passage && (
        <div className="ml-4 mt-3 border-l-2 border-stone-300 pl-3 text-sm" data-testid="audit-passage">
          <p className="text-[11px] font-semibold uppercase tracking-wider text-stone-500">
            {a.outcome === "VERIFIED" ? "Court's reasoning" : "Closest passage in the judgment"}
            {a.paragraph ? ` · ${a.paragraph}` : ""}
          </p>
          <p className="mt-1.5 leading-relaxed">{a.passage}</p>
        </div>
      )}
    </div>
  );
}

/** Every further proposition the brief cites this authority for, each with its own verdict, audit and later treatment. */
function Propositions({ items }: { items: Proposition[] }) {
  if (items.length === 0) return null;
  return (
    <div className="mt-5 space-y-4 border-t border-stone-200 pt-4" data-testid="propositions">
      {items.map((p, i) => (
        <section key={i} className="rounded-lg border border-stone-200 bg-white p-4" data-testid="proposition">
          <div className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1">
            <p className="text-sm font-semibold uppercase tracking-wide text-slate-900">Also relied on for</p>
            {p.brief_locations && p.brief_locations.length > 0 && (
              <p className="text-xs text-stone-500">{p.brief_locations.map((l) => l.replace("Mentioned in brief: ", "")).join(" · ")}</p>
            )}
          </div>
          <p className="mt-1.5 text-sm leading-relaxed text-slate-800">{p.claim}</p>
          <div className="mt-2">
            {p.verdict ? (
              <VerdictBadge verdict={p.verdict} />
            ) : (
              <span className="inline-flex rounded-full border border-stone-300 bg-stone-50 px-3 py-0.5 text-xs font-semibold text-stone-600">Not compared</span>
            )}
          </div>
          {p.audit ? (
            <p className="mt-2 text-sm leading-relaxed text-slate-800">
              {p.audit.explanation}
              {p.audit.paragraph && p.audit.outcome === "VERIFIED" ? ` (${p.audit.paragraph})` : ""}
            </p>
          ) : (
            p.reason && <p className="mt-2 text-sm leading-relaxed text-stone-600">{p.reason}</p>
          )}
          <AuthorityAuditBlock block={p.authority_audit} status={p.authority_audit_status} />
        </section>
      ))}
    </div>
  );
}

/** A card whose proposition the judgment was not found to carry: it always gets a resolution block. */
export function VerdictBadge({ verdict, pending = false }: { verdict: VerdictKind; pending?: boolean }) {
  const Icon = ICON[verdict];
  if (pending) {
    return (
      <span className="badge-amber inline-flex items-center gap-1 rounded-full border px-3 py-0.5 text-xs font-semibold">
        <span aria-hidden>⚠️</span> Typo Detected — Action Required
      </span>
    );
  }
  return (
    <span
      className={cn(
        "inline-flex items-center gap-1 rounded-full border px-3 py-0.5 text-xs font-semibold",
        verdictStyle(verdict).badge,
      )}
    >
      <Icon size={13} strokeWidth={3} aria-hidden /> {verdictMeta(verdict).label}
      <InfoTip term={verdictMeta(verdict).label} className="!ml-0.5" />
    </span>
  );
}

const BADGE_CLS: Record<string, string> = {
  emerald: "badge-green",
  amber: "badge-ratio",
  rose: "badge-red",
  slate: "border-slate-300 bg-slate-100 text-slate-700",
};
const BADGE_ICON: Record<string, typeof Check> = {
  emerald: Check,
  amber: CircleHelp,
  rose: OctagonAlert,
  slate: CircleHelp,
};

/** The two classifications of a citation, side by side: is the citation real, and does the court's reasoning support the point. */
export function DualBadges({ analysis }: { analysis?: Analysis | null }) {
  if (!analysis) return null;
  const items = [
    { key: "citation", ...analysis.citation_verification },
    { key: "substance", ...analysis.substance_verification },
  ];
  return (
    <div className="flex flex-col items-end gap-1.5" data-testid="dual-badges">
      {items.map((b) => {
        const Icon = BADGE_ICON[b.badge_color] ?? Check;
        return (
          <span
            key={b.key}
            data-testid={`badge-${b.key}`}
            className={cn("inline-flex items-center gap-1 rounded-full border px-3 py-0.5 text-xs font-semibold", BADGE_CLS[b.badge_color] ?? BADGE_CLS.slate)}
          >
            <Icon size={13} strokeWidth={3} aria-hidden /> {b.badge_text}
            <InfoTip term={b.badge_text} text={b.tooltip_explanation} className="!ml-0.5" />
          </span>
        );
      })}
    </div>
  );
}

/** Commentary links fetched during verification: shown straight away, nothing to click to load them. */
export function CommentaryLinks({ analysis }: { analysis?: Analysis | null }) {
  const ext = analysis?.external_resources;
  const links: CommentaryLink[] = ext?.commentary_and_analysis ?? [];
  if (!ext || (links.length === 0 && ext.commentary_status !== "none_found")) return null;
  return (
    <details className="group mt-4 rounded-lg border border-stone-200 bg-stone-50 p-3 text-sm" data-testid="commentary">
      <summary className="flex cursor-pointer list-none items-center justify-between text-[11px] font-semibold uppercase tracking-wider text-stone-500">
        <span>Practice Notes &amp; Articles ({links.length})</span>
        <ChevronDown size={14} aria-hidden className="transition-transform group-open:rotate-180" />
      </summary>
      {links.length > 0 ? (
        <>
          <ol className="mt-2 space-y-1.5">
            {links.map((l) => (
              <li key={l.url} className="flex flex-wrap items-baseline gap-x-2">
                <span className="rounded-full border border-stone-300 bg-white px-2 py-px text-[10px] font-medium text-stone-600">{l.badge_label}</span>
                <a href={l.url} target="_blank" rel="noopener noreferrer" className="font-medium text-ink underline underline-offset-2">
                  {l.title}
                </a>
                <span className="text-xs text-stone-500">{l.source_name}</span>
              </li>
            ))}
          </ol>
          {links.length < 4 && (
            <p className="mt-2 text-[11px] text-stone-500">
              {links.length} verified link{links.length === 1 ? "" : "s"} found for this case.
            </p>
          )}
        </>
      ) : (
        <p className="mt-1 text-stone-600">
          No commentary links were found for this case.
          {ext.suggested_query_terms?.length ? ` Try searching: ${ext.suggested_query_terms.join(", ")}.` : ""}
        </p>
      )}
    </details>
  );
}

const ACCURACY = {
  verbatim: { label: "Verbatim", cls: "badge-green" },
  paraphrased: { label: "Paraphrased", cls: "border-slate-300 bg-slate-100 text-slate-700" },
  altered: { label: "Altered", cls: "badge-amber" },
  distorted: { label: "Distorted", cls: "badge-amber" },
  unconfirmed: { label: "Citation Exists · Holding Unverified", cls: "badge-ratio", tip: "Ratio Unconfirmed" },
  reference_only: { label: "Reference Only", cls: "border-slate-300 bg-slate-100 text-slate-700" },
} as const;

/** Secondary badge under the status: how faithfully quoted text matches the judgment. Nothing when nothing was quoted. */
export function QuotationBadge({ accuracy }: { accuracy?: string | null }) {
  const a = accuracy && accuracy in ACCURACY ? (ACCURACY[accuracy as keyof typeof ACCURACY] as { label: string; cls: string; tip?: string }) : null;
  if (!a) return null;
  return (
    <span className={cn("inline-flex items-center rounded-full border px-2.5 py-0.5 text-[11px] font-medium", a.cls)}>
      {accuracy === "unconfirmed" ? (
        <>
          {a.label}
          <InfoTip term={a.tip ?? a.label} className="!ml-0.5 !h-3.5 !w-3.5 !text-[11px]" />
        </>
      ) : (
        <>
          Quotation Accuracy
          <InfoTip term="Quotation Accuracy" className="!ml-0.5 !h-3.5 !w-3.5 !text-[11px]" />: {a.label}
          <InfoTip term={a.label} className="!ml-0.5 !h-3.5 !w-3.5 !text-[11px]" />
        </>
      )}
    </span>
  );
}

export interface CardData {
  analysis?: Analysis | null;
  audit?: AuditData | null;
  authority_audit?: CitationAuditBlockData | null;
  authority_audit_status?: string | null;
  propositions?: Proposition[];
  case_assist?: RecommendationCardData[];
  case_assist_status?: string | null;
  case_assist_notice?: string | null;
  source_anchor?: SourceAnchor | null;
  diff_ops?: DiffOp[] | null;
  quote_ratio?: number | null;
  judgment_holding_snippet?: string | null;
  quote_note?: string | null;
  /** An unreported case number and decision date the brief states with this citation (metadata, not the claim). */
  docket?: string | null;
  decided_on?: string | null;
  discrepancy?: Discrepancy | null;
  brief_location?: string | null;
  brief_locations?: string[];
  sources?: ExternalSource[];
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
  court?: string | null;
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
function Reason({ text, label }: { text: string; label?: string }) {
  const [open, setOpen] = useState(false);
  const long = text.length > 160;
  return (
    <div className="mt-2 text-sm text-stone-700">
      <p className={cn(long && !open && "line-clamp-2")}>
        {label && <span className="font-medium text-ink">{label} </span>}
        {text}
      </p>
      {long && (
        <button type="button" onClick={() => setOpen((o) => !o)} className="mt-1 text-xs font-medium underline">
          {open ? "Show less" : "Show more"}
        </button>
      )}
    </div>
  );
}

/** The quote-grounding fields of a card, for QuoteDiffCard. */
function grounding(v: CardData) {
  return {
    claim: v.claim,
    quotation_accuracy: v.evidence?.quotation_accuracy,
    source_anchor: v.source_anchor,
    diff_ops: v.diff_ops,
    quote_ratio: v.quote_ratio,
    judgment_holding_snippet: v.judgment_holding_snippet,
    quote_note: v.quote_note,
  };
}

const at = (locs: string[]) => (locs.length ? ` in the brief at ${locs.join(" | ")}` : " in the brief");

/** Scenario A (a typo elsewhere in the brief) and scenario B (every citation is off; the court record differs). */
function DiscrepancyNotice({
  d,
  caseName,
  claim,
  onRecheck,
  onKeepOriginal,
}: {
  d: Discrepancy;
  caseName: string;
  claim: string;
  onRecheck?: (values: RecheckValues) => Promise<string | null>;
  onKeepOriginal?: (values: RecheckValues) => Promise<string | null>;
}) {
  const [state, setState] = useState<"idle" | "accepting" | "keeping">("idle");
  const [error, setError] = useState<string | null>(null);
  if (d.kind === "internal") {
    return (
      <div className="mt-3 rounded-lg border border-amber-200 bg-[#FFFBEB] p-3 text-sm leading-relaxed text-[#92400E]">
        <p className="font-semibold">Internal Discrepancy Detected:</p>
        <ul className="mt-1 list-disc space-y-0.5 pl-5">
          {d.typos.map((t) => (
            <li key={t.citation}>
              Cited as {t.citation}
              {at(t.locations)}.
            </li>
          ))}
          <li>
            Also cited as {d.valid.citation}
            {at(d.valid.locations)}.
          </li>
        </ul>
        <p className="mt-1.5">
          CiteSafe verified the authority using the authentic record ({d.valid.citation}). Please correct the typo in your
          brief before filing.
        </p>
      </div>
    );
  }
  if (d.kind === "name") {
    return (
      <div className="mt-3 rounded-lg border border-amber-200 bg-[#FFFBEB] p-3 text-sm leading-relaxed text-[#92400E]">
        <p className="font-semibold" data-testid="did-you-mean">
          Did you mean: {d.suggested_citation}?
        </p>
        <p className="mt-1">
          The brief names the case &ldquo;{d.cited_name}&rdquo;{at(d.locations)}. The citation is right and the authority was audited
          under the court&apos;s spelling. Please correct the party names in your brief.
        </p>
        {onRecheck && (
          <button
            type="button"
            disabled={state !== "idle"}
            onClick={async () => {
              setState("accepting");
              setError(null);
              const err = await onRecheck({ case_name: d.suggested_case_name, reporter: d.cited, claim });
              if (err) {
                setError(err);
                setState("idle");
              }
            }}
            className="mt-2 rounded-md bg-ink px-3 py-1.5 text-xs font-semibold text-white disabled:opacity-60"
          >
            {state === "accepting" ? "Verifying…" : "Accept Suggestion"}
          </button>
        )}
        {error && <p className="mt-2 text-xs text-[#B91C1C]">{error}</p>}
      </div>
    );
  }
  if (d.kind === "corrected") {
    return (
      <div className="mt-3 rounded-lg border border-amber-200 bg-[#FFFBEB] p-3 text-sm leading-relaxed text-[#92400E]">
        <p className="font-semibold">Citation Corrected During Audit:</p>
        <ul className="mt-1 list-disc space-y-0.5 pl-5">
          <li>
            Originally cited in brief as: {d.original_citation}
            {d.locations.length ? ` at ${d.locations.join(" | ")}` : ""}.
          </li>
          <li>
            Verified against authentic court record: {d.verified_citation}
            {d.court ? ` (${d.court})` : ""}.
          </li>
        </ul>
        <p className="mt-1.5">Please update this citation in your brief prior to court filing.</p>
      </div>
    );
  }
  if (d.kind === "declined") {
    return (
      <div className="mt-3 rounded-lg border border-amber-200 bg-[#FFFBEB] p-3 text-sm leading-relaxed text-[#92400E]">
        <p className="font-semibold">Original citation kept:</p>
        <p className="mt-1">
          You chose to keep {d.cited}.
          {d.court_records ? ` Court records locate this case as ${d.court_records}${d.court ? ` (${d.court})` : ""}.` : ""} If
          it was a typo after all, correct the citation below and verify again.
        </p>
      </div>
    );
  }
  return (
    <div className="mt-3 rounded-lg border border-amber-200 bg-[#FFFBEB] p-3 text-sm leading-relaxed text-[#92400E]">
      <p className="font-semibold" data-testid="did-you-mean">
        Did you mean: {d.suggested_citation ?? `${caseName}, ${d.court_records}`}?
      </p>
      <p className="mt-1.5 font-semibold">Potential Citation Typo Detected:</p>
      <ul className="mt-1 list-disc space-y-0.5 pl-5">
        <li>
          Brief cites: {caseName}, {d.cited}
          {at(d.locations)}.
        </li>
        <li>
          Court records locate: {d.court_records}
          {d.court ? ` (${d.court})` : ""}.
        </li>
      </ul>
      {onRecheck && onKeepOriginal && (
        <>
          <div className="mt-2 flex flex-wrap gap-2">
            <button
              type="button"
              disabled={state !== "idle"}
              onClick={async () => {
                setState("accepting");
                setError(null);
                const err = await onRecheck({ case_name: d.suggested_case_name ?? caseName, reporter: d.court_records, claim });
                if (err) {
                  setError(err);
                  setState("idle");
                }
              }}
              className="rounded-md bg-ink px-3 py-1.5 text-xs font-semibold text-white disabled:opacity-60"
            >
              {state === "accepting" ? "Verifying…" : "Accept Suggestion"}
            </button>
            <button
              type="button"
              disabled={state !== "idle"}
              onClick={async () => {
                setState("keeping");
                setError(null);
                const err = await onKeepOriginal({ case_name: caseName, reporter: d.cited, claim });
                if (err) {
                  setError(err);
                  setState("idle");
                }
              }}
              className="rounded-md border border-stone-300 bg-white px-3 py-1.5 text-xs font-semibold text-stone-700 disabled:opacity-60"
            >
              {state === "keeping" ? "Looking up…" : "Keep Original Citation"}
            </button>
          </div>
          <p className="mt-1.5 text-[11px] text-[#92400E]/80">
            Accept is free. Keeping the original looks up {d.cited} exactly as written and uses 1 draft. The score and the PDF
            report stay locked until you choose.
          </p>
        </>
      )}
      {error && <p className="mt-2 text-xs text-[#B91C1C]">{error}</p>}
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
  onKeepOriginal,
  embedded,
}: {
  /** Keep Original Citation on a typo card: verbatim lookup of the string as written (costs 1 draft). */
  onKeepOriginal?: (values: RecheckValues) => Promise<string | null>;
  v: CardData;
  /** Citations found inside this judgment (secondary): shown, never verified. */
  embedded?: SecondaryCitation[];
  /** When given, flagged cards offer "check and verify again". Resolves to an error message or null. */
  onRecheck?: (values: RecheckValues) => Promise<string | null>;
}) {
  const caseName = v.case_name || v.title || v.citation;
  const squash = (t: string | null | undefined) => (t ?? "").toLowerCase().replace(/[^a-z0-9]+/g, "");
  const pending = isPending(v);
  const showMatched = !!v.title && v.verdict !== "FABRICATED_PRECEDENT" && squash(v.title) !== squash(caseName);
  // the law changed on this point: say so first (red bar, red badge, Good Law Status right under the claim)
  const adverse = !pending && !!v.authority_audit && DEAD_ON_POINT.includes(v.authority_audit.treatment_status);
  return (
    <article
      className={cn(
        "rounded-xl border border-stone-200 border-l-4 bg-white p-5 shadow-sm transition-[transform,box-shadow] hover:-translate-y-0.5 hover:shadow-md",
        pending ? "border-l-amber-500" : adverse ? "border-l-red-600" : verdictStyle(v.verdict).bar,
      )}
    >
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="min-w-0">
          <h3 className="text-xl font-bold leading-snug text-ink">{caseName}</h3>
          <p className="mt-0.5 text-sm text-stone-500">
            {v.serial_no ? `Sr. No. ${v.serial_no} \u2022 ` : ""}
            {v.citation}
            {v.docket ? ` \u2022 ${v.docket}` : ""}
            {v.decided_on ? ` \u2022 decided ${new Date(`${v.decided_on}T00:00:00`).toLocaleDateString("en-IN", { day: "numeric", month: "long", year: "numeric" })}` : ""}
          </p>
        </div>
        <div className="flex flex-col items-end gap-1.5">
          {adverse && v.authority_audit && <TreatmentBadge status={v.authority_audit.treatment_status} label={v.authority_audit.treatment_label} />}
          {pending || !v.analysis ? <VerdictBadge verdict={v.verdict} pending={pending} /> : <DualBadges analysis={v.analysis} />}
          <QuotationBadge accuracy={v.evidence?.quotation_accuracy} />
        </div>
      </div>
      {v.match_note && (
        <p className="mt-2 inline-block rounded-md bg-[#FEF3C7] px-2.5 py-1 text-xs font-medium text-[#B45309]">
          {v.match_note}
        </p>
      )}
      {showMatched && <p className="mt-1 text-xs text-stone-500">Matched: {v.title}</p>}
      {v.discrepancy && (
        <DiscrepancyNotice d={v.discrepancy} caseName={caseName} claim={v.claim} onRecheck={onRecheck} onKeepOriginal={onKeepOriginal} />
      )}

      {v.verdict === "FABRICATED_PRECEDENT" && (
        <div className="mt-3 rounded-lg bg-[#FEE2E2] p-4 text-[#B91C1C]">
          <p className="font-semibold">No record of this citation was found.</p>
          <p className="mt-1 text-sm">
            Nothing matched on IndianKanoon, court portals or legal digests. Do not cite it until you have the
            judgment in hand.
          </p>
          {v.discrepancy?.kind === "declined" && v.reason && <p className="mt-2 text-sm">{v.reason}</p>}
        </div>
      )}

      {v.verdict !== "FABRICATED_PRECEDENT" && v.verdict !== "RATIO_UNCONFIRMED" && v.verdict !== "VERIFIED_GOOD_LAW" && <Locations v={v} />}

      {/* one order on every card: claimed, (adverse status), court held, the judgment's excerpt, why it passed, good law, recommended authorities */}
      {v.verdict === "MISQUOTED_JUDGMENT" && (
        <>
          <ClaimBlock v={v} />
          <Reason text={v.actual_holding || v.reason} label="Court Held:" />
          {v.actual_holding && <Reason text={v.reason} label="Why:" />}
          <QuoteDiffCard v={grounding(v)} />
          {v.url && <SourceLink url={v.url} />}
        </>
      )}

      {v.verdict === "VERIFIED_GOOD_LAW" && (
        <>
          <ClaimBlock v={v} />
          {adverse && <AuthorityAuditBlock block={v.authority_audit} status={v.authority_audit_status} />}
          {!pending && <Reason text={v.reason} label={v.evidence?.quotation_accuracy === "reference_only" ? "Note:" : "Court Held:"} />}
          {!pending && <QuoteDiffCard v={grounding(v)} />}
          <AuditBlock v={v} showPassage={false} />
        </>
      )}

      {v.verdict === "RATIO_UNCONFIRMED" && (
        <div className="mt-2">
          <div
            className="rounded-lg border border-[#FCD34D] bg-[#FFFBEB] p-3 text-sm leading-relaxed text-[#92400E]"
            data-testid="ratio-unconfirmed-notice"
          >
            {RATIO_UNCONFIRMED_NOTICE}
          </div>
          <ClaimBlock v={v} />
          <AuditBlock v={v} />
          {v.url && <SourceLink url={v.url} />}
        </div>
      )}

      {v.verdict !== "FABRICATED_PRECEDENT" && v.verdict !== "RATIO_UNCONFIRMED" && v.verdict !== "VERIFIED_GOOD_LAW" && v.verdict !== "MISQUOTED_JUDGMENT" && !pending && (
        <Reason text={v.reason} />
      )}
      {(v.verdict === "VERIFIED_GOOD_LAW" || v.verdict === "EXISTENCE_CONFIRMED") && v.url && <SourceLink url={v.url} />}
      {corroborationOf(v) && <MentionedIn c={corroborationOf(v)!} />}
      {v.verdict === "UNVERIFIED_REFERENCE" && !pending && v.url && !corroborationOf(v) && (
        <p className="mt-3 text-sm">
          <span className="font-medium">Seen only on:</span> {v.court || "a web source"}
          <SourceLink url={v.url} label="View the source" />
        </p>
      )}

      {v.verdict === "UNVERIFIED_REFERENCE" && !pending && <AlsoFoundIn sources={v.sources ?? []} />}

      {!(adverse && v.verdict === "VERIFIED_GOOD_LAW") && <AuthorityAuditBlock block={v.authority_audit} status={v.authority_audit_status} />}

      {/* shown from the server's data, the same rule as the PDF: cards, or the notice of a search that found none */}
      {!pending && ((v.case_assist?.length ?? 0) > 0 || v.case_assist_status === "pending" || v.case_assist_status === "none") && (
        <CaseAssistBlock status={v.case_assist_status} cards={v.case_assist} notice={v.case_assist_notice} />
      )}

      <Propositions items={v.propositions ?? []} />

      {embedded && embedded.length > 0 && <EmbeddedCitations items={embedded} />}

      {onRecheck && !pending && v.verdict !== "VERIFIED_GOOD_LAW" && v.verdict !== "EXISTENCE_CONFIRMED" && (
        <RecheckPanel
          initial={{ case_name: v.case_name ?? "", reporter: v.reporter ?? "", claim: v.claim }}
          prompt={
            v.discrepancy?.kind === "declined"
              ? "You kept the original citation. If it was a typo, correct the case name or citation and verify again."
              : v.verdict === "RATIO_UNCONFIRMED"
              ? "If the claim is misstated, correct it and verify again; otherwise confirm the pinpoint paragraph in the judgment before relying on it."
              : v.verdict === "FABRICATED_PRECEDENT"
              ? "Nothing matched. If the case name or citation has a typo, correct it and verify again."
              : v.verdict === "UNVERIFIED_REFERENCE"
                ? "The judgment text was not read. Correct the case name or citation if there is a typo, then verify again."
                : "Check that the case, citation and claim below are what your brief actually says, fix any slip, and verify again."
          }
          onVerify={onRecheck}
        />
      )}
      {v.verdict === "UNVERIFIED_REFERENCE" && !pending && (
        <p className="mt-4 border-t border-stone-200 pt-3 text-xs italic leading-relaxed text-stone-600">{SEMI_CAUTION}</p>
      )}

      <CommentaryLinks analysis={v.analysis} />
    </article>
  );
}
