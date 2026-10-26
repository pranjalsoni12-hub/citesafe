"use client";

import { ExternalLink } from "lucide-react";
import { useState } from "react";
import { LABELS } from "@/lib/labels";
import type { FortifierResult } from "@/lib/types";

/** A drafted block as paragraphs: blank-line separated, and a literal "\n" a model sent becomes a real break. */
function paragraphs(text: string): string[] {
  return text
    .replace(/\\r\\n|\\n|\\r/g, "\n")
    .split(/\n\s*\n/)
    .map((p) => p.replace(/\s+/g, " ").trim())
    .filter(Boolean);
}

function Part({ n, title, children }: { n: number; title: string; children: React.ReactNode }) {
  return (
    <div className="mt-4">
      <p className="text-[11px] font-semibold uppercase tracking-wider text-indigo-900">
        {n}. {title}
      </p>
      <div className="mt-1 leading-relaxed text-slate-800">{children}</div>
    </div>
  );
}

/** Fortify Your Brief: one recommended additional ground for the whole draft, shown after every citation, in four parts. */
export function FortifierBlock({ result }: { result?: FortifierResult | null }) {
  const [copied, setCopied] = useState(false);
  if (!result) return null;
  const b = result.block;
  const paras = b ? paragraphs(b.mogha_drafted_block) : [];
  const meta = b ? [b.forum, b.proceeding, b.legal_basis].filter(Boolean).join(" · ") : "";
  return (
    <section className="mt-8 rounded-xl border-2 border-indigo-200 bg-indigo-50/40 p-5 text-sm" data-testid="fortifier">
      <h2 className="text-base font-bold text-indigo-950">{LABELS.FORTIFIER}</h2>
      {result.status !== "found" || !b ? (
        <p className="mt-2 text-stone-700">{result.note || "No additional ground was identified for this draft."}</p>
      ) : (
        <>
          <p className="mt-2 text-base font-semibold text-ink">{b.identified_missing_gap}</p>
          {meta && <p className="text-xs text-stone-600">{meta}</p>}
          {b.legal_basis_note && <p className="mt-1 text-xs font-medium text-amber-800">{b.legal_basis_note}</p>}
          <Part n={1} title="What can be strengthened">
            <p>{b.gap || b.identified_missing_gap}</p>
          </Part>
          <Part n={2} title="Why this helps your case">
            <p>{b.strategic_impact || b.proposition}</p>
            {b.factual_anchor && <p className="mt-1 text-xs text-stone-600">From your draft: “{b.factual_anchor}”</p>}
          </Part>
          <Part n={3} title="Supporting authority">
            <p className="font-medium">
              {b.recommended_authority_name}
              {b.recommended_authority_citation ? `, ${b.recommended_authority_citation}` : ""}
              {b.bench_metric ? <span className="font-normal text-stone-600"> ({b.bench_metric})</span> : null}{" "}
              {b.recommended_authority_url && (
                <a href={b.recommended_authority_url} target="_blank" rel="noopener noreferrer" className="inline-flex items-center gap-0.5 text-xs font-medium underline underline-offset-2">
                  View on IndianKanoon <ExternalLink size={11} aria-hidden />
                </a>
              )}
            </p>
            {(b.authority_ratio || b.authority_excerpt) && <p className="mt-1 italic">Ratio: “{b.authority_ratio || b.authority_excerpt}”</p>}
            {b.audit_status === "not_checked" && <p className="mt-1 text-xs font-medium text-amber-800" data-testid="not-checked">{LABELS.NOT_CHECKED}</p>}
          </Part>
          <Part n={4} title="Ready-to-insert pleading">
            <p className="text-xs text-stone-600">Insert: {b.insertion_point_in_draft}</p>
            <div className="mt-2 rounded-md border border-dashed border-indigo-300 bg-white p-3">
              <div className="space-y-3 font-serif text-[15px] leading-relaxed text-ink" data-testid="fortifier-draft">
                {paras.map((p, i) => (
                  <p key={i}>{p}</p>
                ))}
              </div>
              <button
                type="button"
                className="mt-3 rounded-md bg-ink px-3 py-1.5 text-xs font-semibold text-white hover:opacity-90"
                onClick={() => {
                  void navigator.clipboard?.writeText(paras.join("\n\n")).then(() => setCopied(true)).catch(() => undefined);
                }}
              >
                {copied ? "Copied" : "Copy pleading"}
              </button>
            </div>
          </Part>
          {b.disclaimer && <p className="mt-3 text-[11px] text-stone-500">{b.disclaimer}</p>}
        </>
      )}
    </section>
  );
}
