"use client";

import { ExternalLink } from "lucide-react";
import { useState } from "react";
import type { FortifierResult } from "@/lib/types";

/** Premium Fortifier: one missing ground for the whole draft, shown last, after every citation has been verified. */
export function FortifierBlock({ result }: { result?: FortifierResult | null }) {
  const [copied, setCopied] = useState(false);
  if (!result) return null;
  const b = result.block;
  return (
    <section className="mt-8 rounded-xl border-2 border-indigo-200 bg-indigo-50/40 p-5 text-sm" data-testid="fortifier">
      <p className="text-[11px] font-bold uppercase tracking-wider text-indigo-900">Premium Fortifier · a ground the draft does not plead</p>
      {result.status !== "found" || !b ? (
        <p className="mt-2 text-stone-700">{result.note || "No additional ground was identified for this draft."}</p>
      ) : (
        <>
          <p className="mt-2 text-base font-semibold text-ink">{b.identified_missing_gap}</p>
          {b.legal_basis && <p className="text-xs text-stone-600">{b.legal_basis}</p>}
          {(b.forum || b.statutory_prerequisite) && (
            <p className="text-xs text-stone-600">
              {[b.forum, b.statutory_prerequisite && `Prerequisite: ${b.statutory_prerequisite}`].filter(Boolean).join(" · ")}
            </p>
          )}
          {b.legal_basis_note && <p className="mt-1 text-xs font-medium text-amber-800">{b.legal_basis_note}</p>}
          {b.factual_anchor && (
            <p className="mt-2 text-stone-700">
              <span className="font-medium">From your draft:</span> “{b.factual_anchor}”
            </p>
          )}
          <p className="mt-2 text-stone-700">
            <span className="font-medium">Authority:</span> {b.recommended_authority_name}
            {b.recommended_authority_citation ? `, ${b.recommended_authority_citation}` : ""}
            {b.bench_metric ? ` (${b.bench_metric})` : ""}{" "}
            {b.recommended_authority_url && (
              <a href={b.recommended_authority_url} target="_blank" rel="noopener noreferrer" className="inline-flex items-center gap-0.5 font-medium underline underline-offset-2">
                View on IndianKanoon <ExternalLink size={11} aria-hidden />
              </a>
            )}
          </p>
          <p className="mt-1 text-stone-700">
            <span className="font-medium">Insert:</span> {b.insertion_point_in_draft}
          </p>
          <div className="mt-3 rounded-md border border-dashed border-indigo-300 bg-white p-3">
            <p className="text-[11px] font-semibold uppercase tracking-wider text-stone-500">
              Ready to insert ({b.drafting_format === "pleading" ? "THAT / BECAUSE" : "numbered submissions"})
            </p>
            <p className="mt-1 whitespace-pre-wrap text-ink">{b.mogha_drafted_block}</p>
            <button
              type="button"
              className="mt-2 rounded-md border border-stone-300 px-2.5 py-1 text-xs font-medium hover:bg-stone-50"
              onClick={() => {
                void navigator.clipboard?.writeText(b.mogha_drafted_block).then(() => setCopied(true)).catch(() => undefined);
              }}
            >
              {copied ? "Copied" : "Copy block"}
            </button>
          </div>
          {b.disclaimer && <p className="mt-2 text-[11px] text-stone-500">{b.disclaimer}</p>}
        </>
      )}
    </section>
  );
}
