import Link from "next/link";
import { Check } from "lucide-react";
import { Reveal } from "@/components/Motion";
import { ADDONS, DRAFT_COUNT_ROWS, PRICING_RULES, TIERS } from "@/lib/content";
import { cn } from "@/lib/cn";

/** The four plans as wide horizontal cards, then the extra-citation add-ons and the counting rules: shown on /pricing and on the landing page. */
export function PricingGrid() {
  return (
    <div className="space-y-4">
      {TIERS.map((t, i) => (
        <Reveal key={t.name} delay={i * 0.08}>
          <div
            className={cn(
              "grid items-center gap-6 rounded-2xl border p-6 transition-shadow hover:shadow-md md:grid-cols-[1fr_1.4fr_auto] md:p-8",
              t.featured ? "border-[#111] bg-white shadow-sm" : "border-stone-200 bg-white",
            )}
          >
            <div>
              <h3 className="text-sm font-semibold uppercase tracking-[0.18em] text-stone-500">{t.name}</h3>
              <p className="mt-2 font-serif text-4xl text-stone-900">{t.price}</p>
              <p className="mt-1 text-sm text-stone-500">{t.period}</p>
            </div>
            <ul className="grid gap-2 text-sm text-stone-700 sm:grid-cols-2">
              {t.features.map((f) => (
                <li key={f} className="flex items-start gap-2">
                  <Check size={16} className="mt-0.5 shrink-0 text-emerald-600" /> {f}
                </li>
              ))}
            </ul>
            <Link
              href="/contact"
              className={cn(
                "rounded-full px-6 py-3 text-center text-sm font-medium",
                t.featured ? "bg-[#111] text-white" : "border border-stone-300 text-stone-900 hover:bg-stone-100",
              )}
            >
              {t.cta}
            </Link>
          </div>
        </Reveal>
      ))}
      <Reveal>
        <div className="rounded-2xl border border-stone-200 bg-white p-6 md:p-8">
          <h3 className="text-sm font-semibold uppercase tracking-[0.18em] text-stone-500">How drafts are counted</h3>
          <dl className="mt-3 grid gap-3 sm:grid-cols-3">
            {DRAFT_COUNT_ROWS.map((r) => (
              <div key={r.range} className="rounded-xl bg-stone-50 p-4">
                <dt className="text-sm text-stone-600">{r.range}</dt>
                <dd className="mt-1 font-serif text-2xl text-stone-900">
                  {r.drafts} draft{r.drafts === 1 ? "" : "s"}
                </dd>
              </div>
            ))}
          </dl>
          <h3 className="mt-8 text-sm font-semibold uppercase tracking-[0.18em] text-stone-500">Extra citations: pause &amp; unlock</h3>
          <p className="mt-2 text-sm text-stone-600">For a draft with more than 10 unique citations, unlocked in blocks of 5. One charge per block.</p>
          <dl className="mt-4 grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
            {ADDONS.map((a) => (
              <div key={a.range} className="rounded-xl bg-stone-50 p-4">
                <dt className="text-sm text-stone-600">{a.range}</dt>
                <dd className="mt-1 font-serif text-2xl text-stone-900">{a.price}</dd>
              </div>
            ))}
          </dl>
          <ul className="mt-5 list-disc space-y-1.5 pl-5 text-sm text-stone-600">
            {PRICING_RULES.map((r) => (
              <li key={r}>{r}</li>
            ))}
          </ul>
        </div>
      </Reveal>
    </div>
  );
}
