import type { Metadata } from "next";
import Image from "next/image";
import { notFound } from "next/navigation";
import showcase from "@/data/showcase.json";
import { PreviewSlide } from "@/components/PreviewSlide";
import type { UnresolvedCitation, Verdict } from "@/lib/types";

/** Unlisted: renders the REAL components with the REAL results of the sample brief, in a window frame.
 *  Headless Chrome captures these pages into public/showcase/slide-N.png for the homepage tour. */
export const metadata: Metadata = { title: "Preview | CiteSafe", robots: { index: false, follow: false } };

export function generateStaticParams() {
  return [{ slide: "1" }, { slide: "2" }, { slide: "3" }];
}

const verdicts = showcase.verdicts as unknown as Verdict[];
const unresolved = showcase.unresolved as unknown as UnresolvedCitation[];

function Frame({ children }: { children: React.ReactNode }) {
  return (
    <div className="fixed inset-0 z-[100] overflow-hidden bg-stone-200">
      <div className="flex h-full flex-col bg-parchment">
        <div className="flex items-center gap-3 border-b border-stone-300 bg-stone-100 px-4 py-2.5">
          <span className="flex gap-2">
            <i className="h-3 w-3 rounded-full bg-[#FF5F57]" />
            <i className="h-3 w-3 rounded-full bg-[#FEBC2E]" />
            <i className="h-3 w-3 rounded-full bg-[#28C840]" />
          </span>
          <span className="mx-auto rounded-md bg-white px-10 py-1 text-xs text-stone-500 ring-1 ring-stone-200">
            citesafe.app/verify
          </span>
          <span className="w-14" />
        </div>
        <div className="flex items-center justify-between border-b border-stone-200/60 bg-stone-50 px-8 py-3">
          <Image src="/logo.svg" alt="CiteSafe" width={740} height={205} className="h-10 w-auto" />
          <span className="rounded-full bg-stone-100 px-3 py-1 text-xs text-stone-600 ring-1 ring-stone-200">
            Sample brief · {showcase.citations_total} citations
          </span>
        </div>
        <div className="flex-1 overflow-hidden px-10 pb-6">
          <div className="mx-auto max-w-5xl">{children}</div>
        </div>
      </div>
    </div>
  );
}

export default async function PreviewPage({ params }: { params: Promise<{ slide: string }> }) {
  const { slide } = await params;
  if (slide !== "1" && slide !== "2" && slide !== "3") notFound();

  // Slide 2 features the two sample claims that were written to misstate their judgments.
  const shown =
    slide === "1"
      ? verdicts
      : slide === "2"
        ? ["Lalita", "Maneka"].flatMap((n) => verdicts.filter((v) => v.verdict === "MISQUOTED_JUDGMENT" && v.case_name.includes(n)))
        : verdicts.filter((v) => v.verdict === "FABRICATED_PRECEDENT");
  return (
    <Frame>
      <PreviewSlide slide={slide} verdicts={shown} unresolved={slide === "1" ? unresolved : []} />
    </Frame>
  );
}
