"use client";

import { VerdictCard } from "./VerdictCard";
import { VerificationResults } from "./VerificationResults";
import type { UnresolvedCitation, Verdict } from "@/lib/types";

const noop = async () => null;

/** Client wrapper so the unlisted /preview pages can render the real components with inert handlers. */
export function PreviewSlide({
  slide,
  verdicts,
  unresolved,
}: {
  slide: "1" | "2" | "3";
  verdicts: Verdict[];
  unresolved: UnresolvedCitation[];
}) {
  if (slide === "1") {
    return (
      <VerificationResults
        verdicts={verdicts}
        unresolved={unresolved}
        finished
        onRecheck={noop}
        onRecheckUnresolved={noop}
        onKeepOriginal={noop}
        onExport={() => undefined}
      />
    );
  }
  return (
    <>
      <h2 className="mb-1 mt-8 text-3xl text-ink">
        {slide === "2"
          ? "Misquoted Judgment: the case is real, the claim is not"
          : "Fabricated Precedent: no such judgment exists"}
      </h2>
      <p className="mb-6 text-stone-600">
        {slide === "2"
          ? "Your claim beside what the judgment actually held, with a link to the source."
          : "Flagged because nothing matches on IndianKanoon."}
      </p>
      <div className="space-y-4">
        {verdicts.map((v) => (
          <VerdictCard key={v.id} v={v} onRecheck={noop} />
        ))}
      </div>
    </>
  );
}
