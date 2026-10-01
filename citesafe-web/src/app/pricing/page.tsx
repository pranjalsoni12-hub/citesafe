import type { Metadata } from "next";
import Link from "next/link";
import { Check } from "lucide-react";
import { Reveal } from "@/components/Motion";
import { TIERS } from "@/lib/content";
import { cn } from "@/lib/cn";

export const metadata: Metadata = { title: "Pricing | CiteSafe" };

export default function PricingPage() {
  return (
    <div className="mx-auto max-w-5xl px-4 py-16 sm:px-6">
      <h1 className="text-5xl text-ink">Pricing</h1>
      <p className="mt-3 text-stone-600">Beta Access: Payments not yet live. Nothing is charged today.</p>

      <div className="mt-14 grid divide-y divide-stone-200 md:grid-cols-3 md:divide-x md:divide-y-0">
        {TIERS.map((t, i) => (
          <Reveal key={t.name} delay={i * 0.08} className="py-8 md:px-8 md:py-2 md:first:pl-0 md:last:pr-0">
            <div className={cn("flex h-full flex-col transition-transform hover:-translate-y-1", t.featured && "md:-my-2")}>
              <h2 className="text-sm font-semibold uppercase tracking-[0.18em] text-stone-500">{t.name}</h2>
              <p className="mt-3 font-serif text-5xl text-stone-900">{t.price}</p>
              <p className="text-sm text-stone-500">{t.period}</p>
              <ul className="mt-6 flex-1 space-y-2 text-sm text-stone-700">
                {t.features.map((f) => (
                  <li key={f} className="flex items-center gap-2">
                    <Check size={16} className="text-emerald-600" /> {f}
                  </li>
                ))}
              </ul>
              <Link
                href="/contact"
                className={cn(
                  "mt-8 rounded-full px-5 py-2.5 text-center text-sm font-medium",
                  t.featured ? "bg-[#111] text-white" : "border border-stone-300 text-stone-900 hover:bg-stone-100",
                )}
              >
                Ask about this plan
              </Link>
            </div>
          </Reveal>
        ))}
      </div>
    </div>
  );
}
