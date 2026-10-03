import type { Metadata } from "next";
import { VerificationWorkspace } from "@/components/VerificationWorkspace";

export const metadata: Metadata = { title: "Verify Citations | CiteSafe" };

export default function VerifyPage() {
  return (
    <div className="mx-auto max-w-6xl px-4 py-16 sm:px-6">
      <h1 className="text-5xl text-ink">Verify Citations</h1>
      <p className="mb-8 mt-3 max-w-2xl text-stone-600">
        Every citation is checked against court records and given a clear status. A citation that could not be looked
        up gets no verdict and is listed separately.
      </p>
      <VerificationWorkspace />
    </div>
  );
}
