import type { Metadata } from "next";
import { PricingGrid } from "@/components/PricingGrid";

export const metadata: Metadata = { title: "Pricing | CiteSafe" };

export default function PricingPage() {
  return (
    <div className="mx-auto max-w-5xl px-4 py-16 sm:px-6">
      <h1 className="text-5xl text-ink">Pricing</h1>
      <p className="mt-3 text-stone-600">Beta Access: Payments not yet live. Nothing is charged today.</p>
      <div className="mt-14">
        <PricingGrid />
      </div>
    </div>
  );
}
