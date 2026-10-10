import type { ReactNode } from "react";

/** Shared frame for the policy pages: heading, last-updated line and readable prose width. */
export function LegalPage({ title, updated, intro, children }: { title: string; updated: string; intro?: string; children: ReactNode }) {
  return (
    <article className="mx-auto max-w-3xl px-4 py-16 sm:px-6">
      <h1 className="text-4xl text-ink sm:text-5xl">{title}</h1>
      <p className="mt-3 text-sm text-stone-500">Last updated: {updated}</p>
      {intro && <p className="mt-6 text-stone-700">{intro}</p>}
      <div className="mt-8 space-y-8 text-[15px] leading-relaxed text-stone-700">{children}</div>
    </article>
  );
}

export function Clause({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section>
      <h2 className="text-xl font-semibold text-stone-900">{title}</h2>
      <div className="mt-2 space-y-3">{children}</div>
    </section>
  );
}

export const LEGAL_UPDATED = "11 October 2026";
