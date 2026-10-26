"use client";

import { useState } from "react";
import { ExternalLink } from "lucide-react";
import { LABELS } from "@/lib/labels";
import type { RecommendationCard as Card, TargetCitation } from "@/lib/types";

const BADGE: Record<Card["type"], string> = {
  SCENARIO_A_PINPOINT: "Right case · wrong pinpoint",
  SCENARIO_B_REPLACEMENT: "Replacement authority",
  OMITTED_COMPANION_PRECEDENT: "Omitted companion precedent",
  UNPLEADED_GROUND: "Unpleaded ground",
};

function cite(t: TargetCitation) {
  return [t.case_name, t.reporter, t.court].filter(Boolean).join(" · ") + (t.pinpoint_paragraph ? ` · para ${t.pinpoint_paragraph}` : "");
}

/** The authority line, with its IndianKanoon link whenever the backend supplied one. */
function AuthorityLine({ t, extra }: { t: TargetCitation; extra?: string }) {
  return (
    <p className="mt-2 text-xs text-stone-600">
      {cite(t)}
      {extra ? ` · ${extra}` : ""}
      {t.url && (
        <a
          href={t.url}
          target="_blank"
          rel="noopener noreferrer"
          className="ml-2 inline-flex items-center gap-0.5 font-medium text-ink underline underline-offset-2"
          data-testid="authority-link"
        >
          View on IndianKanoon <ExternalLink size={11} aria-hidden />
        </a>
      )}
    </p>
  );
}

function Draft({ text }: { text: string }) {
  const [done, setDone] = useState(false);
  return (
    <div className="mt-3 rounded-md border border-dashed border-stone-300 bg-white p-3">
      <p className="text-[11px] font-semibold uppercase tracking-wider text-stone-500">Ready to insert</p>
      <p className="mt-1 whitespace-pre-wrap text-sm text-ink">{text}</p>
      <button
        type="button"
        className="mt-2 rounded-md border border-stone-300 px-2.5 py-1 text-xs font-medium hover:bg-stone-50"
        onClick={() => {
          void navigator.clipboard?.writeText(text).then(() => setDone(true)).catch(() => undefined);
        }}
      >
        {done ? "Copied" : "Copy Draft Text"}
      </button>
    </div>
  );
}

/** A Case Assist card: framing, formulation, operative excerpt, draft box, actions (copy / dismiss). Dismissal is per-viewer, in memory. */
export function RecommendationCard({ card }: { card: Card }) {
  const [hidden, setHidden] = useState(false);
  if (hidden) return null;
  return (
    <div className="mt-3 rounded-lg border border-amber-200 bg-white p-3 text-sm" data-testid="case-assist">
      <div className="flex items-center justify-between gap-2">
        <span className="rounded-full border border-amber-300 bg-white px-2 py-px text-[10px] font-semibold uppercase tracking-wider text-amber-800">
          {BADGE[card.type]}
        </span>
        <button type="button" className="text-xs text-stone-500 underline underline-offset-2" onClick={() => setHidden(true)}>
          Dismiss
        </button>
      </div>
      <p className="mt-2 text-stone-700">{card.framing_reason}</p>
      <p className="mt-2 font-medium text-ink">{card.advocate_style_formulation}</p>
      <AuthorityLine t={card.target_citation} extra={card.target_citation.bench_strength} />
      <blockquote className="mt-1 border-l-2 border-amber-400 pl-3 text-stone-800">{card.operative_ratio_excerpt}</blockquote>
      {card.actions.can_copy && <Draft text={card.ready_to_insert_draft_text} />}
      {card.audit_status === "not_checked" && <p className="mt-2 text-xs font-medium text-amber-800" data-testid="not-checked">{LABELS.NOT_CHECKED}</p>}
      {card.disclaimer && <p className="mt-2 text-[11px] text-stone-500">{card.disclaimer}</p>}
      {card.alternates && card.alternates.length > 0 && (
        <details className="mt-2">
          <summary className="cursor-pointer text-xs font-medium text-stone-600">Another authority ({card.alternates.length})</summary>
          {card.alternates.map((a) => (
            <div key={a.target_citation.case_name + a.target_citation.reporter} className="mt-2">
              <AuthorityLine t={a.target_citation} />
              <blockquote className="mt-1 border-l-2 border-stone-300 pl-3 text-stone-800">{a.operative_ratio_excerpt}</blockquote>
              <Draft text={a.ready_to_insert_draft_text} />
            </div>
          ))}
        </details>
      )}
    </div>
  );
}

/** The uniform fallback shown when no authority cleared the corroboration threshold (or the search could not run). */
export const NO_AUTHORITY_NOTICE =
  "No binding Supreme Court or High Court authority meeting the corroboration threshold was identified for this proposition. Manual primary-record review required.";

/** BLOCK 3 of an unconfirmed card: ALWAYS renders (searching skeleton, the recommended precedent with its draft box, or the uniform banner). */
export function CaseAssistBlock({ status, cards, notice }: { status?: string | null; cards?: Card[]; notice?: string | null }) {
  const list = cards ?? [];
  return (
    <section className="mt-4 rounded-xl border-2 border-amber-300 bg-amber-50/40 p-4" data-testid="case-assist-block" aria-label="Resolution and case assist">
      <p className="text-[11px] font-bold uppercase tracking-wider text-slate-900">{LABELS.CASE_ASSIST}</p>
      {list.length > 0 ? (
        list.map((c) => <RecommendationCard key={c.id} card={c} />)
      ) : status === "pending" ? (
        <div className="mt-3" role="status" aria-live="polite">
          <div className="h-3 w-2/3 animate-pulse rounded bg-amber-200/70" />
          <div className="mt-2 h-3 w-1/2 animate-pulse rounded bg-amber-200/70" />
          <p className="mt-2 text-xs text-stone-600">Looking for a Supreme Court or High Court authority that states this proposition…</p>
        </div>
      ) : (
        <p className="mt-2 rounded-lg border border-amber-300 bg-white p-3 text-sm leading-relaxed text-amber-900" data-testid="no-authority-notice">
          {notice || NO_AUTHORITY_NOTICE}
        </p>
      )}
    </section>
  );
}
