"use client";

import type { HygieneFinding } from "@/lib/types";

const KIND: Record<HygieneFinding["kind"], string> = {
  ai_artifact: "Drafting-tool leftover",
  placeholder: "Placeholder",
  nomenclature: "Nomenclature",
  statute_format: "Statutory format",
};
const DOT: Record<HygieneFinding["severity"], string> = { high: "bg-rose-500", medium: "bg-amber-500", low: "bg-stone-400" };

/** Read-only notes about the brief itself (nothing is rewritten): collapsed by default, shown once the audit finishes. */
export function HygienePanel({ findings }: { findings: HygieneFinding[] }) {
  if (!findings.length) return null;
  return (
    <details className="mt-6 rounded-xl border border-stone-200 bg-white p-4 text-sm" data-testid="hygiene">
      <summary className="cursor-pointer font-medium text-ink">
        Document hygiene · {findings.length} note{findings.length === 1 ? "" : "s"} on the brief
      </summary>
      <p className="mt-2 text-xs text-stone-500">Suggestions only. Your brief is never changed.</p>
      <ul className="mt-3 space-y-2">
        {findings.map((f, i) => (
          <li key={`${f.kind}-${i}`} className="flex gap-2">
            <span className={`mt-1.5 h-2 w-2 shrink-0 rounded-full ${DOT[f.severity]}`} aria-hidden />
            <span>
              <span className="text-[11px] font-semibold uppercase tracking-wider text-stone-500">{KIND[f.kind]}</span>
              {f.location && <span className="ml-2 text-xs text-stone-500">{f.location}</span>}
              <span className="block font-mono text-xs text-stone-800">{f.text}</span>
              <span className="block text-stone-600">{f.suggestion}</span>
            </span>
          </li>
        ))}
      </ul>
    </details>
  );
}
