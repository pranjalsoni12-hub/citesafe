"use client";

import { useState } from "react";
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
    <div className="mt-4 rounded-lg border border-amber-200 bg-amber-50/60 p-3 text-sm" data-testid="case-assist">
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
      <p className="mt-2 text-xs text-stone-600">{cite(card.target_citation)}{card.target_citation.bench_strength ? ` · ${card.target_citation.bench_strength}` : ""}</p>
      <blockquote className="mt-1 border-l-2 border-amber-400 pl-3 text-stone-800">{card.operative_ratio_excerpt}</blockquote>
      {card.actions.can_copy && <Draft text={card.ready_to_insert_draft_text} />}
      {card.disclaimer && <p className="mt-2 text-[11px] text-stone-500">{card.disclaimer}</p>}
      {card.alternates && card.alternates.length > 0 && (
        <details className="mt-2">
          <summary className="cursor-pointer text-xs font-medium text-stone-600">Another authority ({card.alternates.length})</summary>
          {card.alternates.map((a) => (
            <div key={a.target_citation.case_name + a.target_citation.reporter} className="mt-2">
              <p className="text-xs text-stone-600">{cite(a.target_citation)}</p>
              <blockquote className="mt-1 border-l-2 border-stone-300 pl-3 text-stone-800">{a.operative_ratio_excerpt}</blockquote>
              <Draft text={a.ready_to_insert_draft_text} />
            </div>
          ))}
        </details>
      )}
    </div>
  );
}
