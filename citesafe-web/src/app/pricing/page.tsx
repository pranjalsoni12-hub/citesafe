import type { Metadata } from "next";
import { PricingGrid } from "@/components/PricingGrid";

export const metadata: Metadata = { title: "Pricing | CiteSafe" };

export default function PricingPage() {
  return (
    <div className="mx-auto max-w-5xl px-4 py-16 sm:px-6">
      <h1 className="text-5xl text-ink">Pricing</h1>
      <p className="mt-3 text-stone-600">Beta Access: payments are not live yet and nothing is charged today. The trial, pass and add-on rules below apply when payments go live.</p>
      <div className="mt-14">
        <PricingGrid />
      </div>
    </div>
  );
}
