import type { Metadata } from "next";
import { VetWorkspace } from "@/components/VetWorkspace";

export const metadata: Metadata = { title: "Vet Citations | CiteSafe" };

export default function VetPage() {
  return (
    <div className="mx-auto max-w-6xl px-4 py-16 sm:px-6">
      <h1 className="text-5xl text-ink">Vet Citations</h1>
      <p className="mb-8 mt-2 max-w-2xl text-stone-600">
        Every citation is checked against IndianKanoon. Each gets one verdict: Verified Good Law, Misquoted
        Judgment or Fabricated Precedent. A citation that could not be looked up gets no verdict and is listed
        separately.
      </p>
      <VetWorkspace />
    </div>
  );
}
