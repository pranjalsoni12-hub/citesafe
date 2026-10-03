import Link from "next/link";
import { Check } from "lucide-react";
import { Reveal } from "@/components/Motion";
import { TIERS } from "@/lib/content";
import { cn } from "@/lib/cn";

/** The three plans as wide horizontal cards: shown on /pricing and again on the landing page. */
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
    </div>
  );
}
