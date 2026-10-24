"use client";

import { LABELS } from "@/lib/labels";
import type { HygieneFinding } from "@/lib/types";

const KIND: Record<HygieneFinding["kind"], string> = {
  ai_artifact: "Drafting-tool leftover",
  placeholder: "Placeholder",
  nomenclature: "Nomenclature",
  statute_format: "Statutory format",
};
const DOT: Record<HygieneFinding["severity"], string> = { high: "bg-rose-500", medium: "bg-amber-500", low: "bg-stone-400" };

/** Read-only notes about the brief itself (nothing is rewritten), open and in the same four columns as the PDF: Type, Where, Text, Suggestion. */
export function HygienePanel({ findings }: { findings: HygieneFinding[] }) {
  if (!findings.length) return null;
  return (
    <section className="mt-8 rounded-xl border border-stone-200 bg-white p-5 text-sm" data-testid="hygiene">
      <h2 className="text-base font-bold text-ink">
        {LABELS.HYGIENE} <span className="font-normal text-stone-500">· {findings.length}</span>
      </h2>
      <p className="mt-1 text-xs text-stone-500">Suggestions only. Your brief is never changed.</p>
      <div className="mt-3 overflow-x-auto">
        <table className="w-full min-w-[36rem] border-collapse text-left">
          <thead>
            <tr className="border-b border-stone-200 text-[11px] uppercase tracking-wider text-stone-500">
              <th className="py-2 pr-3 font-semibold">Type</th>
              <th className="py-2 pr-3 font-semibold">Where</th>
              <th className="py-2 pr-3 font-semibold">Text</th>
              <th className="py-2 font-semibold">Suggestion</th>
            </tr>
          </thead>
          <tbody>
            {findings.map((f, i) => (
              <tr key={`${f.kind}-${i}`} className="border-b border-stone-100 align-top last:border-0">
                <td className="py-2 pr-3">
                  <span className="inline-flex items-center gap-1.5">
                    <span className={`h-2 w-2 shrink-0 rounded-full ${DOT[f.severity]}`} aria-hidden />
                    {KIND[f.kind]}
                  </span>
                </td>
                <td className="whitespace-nowrap py-2 pr-3 text-xs text-stone-600">{f.location || "—"}</td>
                <td className="py-2 pr-3 font-mono text-xs text-stone-800">{f.text}</td>
                <td className="py-2 text-stone-700">{f.suggestion}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}
