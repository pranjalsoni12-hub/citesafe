import { cn } from "@/lib/cn";
import type { DiffOp, SourceAnchor } from "@/lib/types";

export interface QuoteGrounding {
  claim: string;
  quotation_accuracy?: string | null;
  source_anchor?: SourceAnchor | null;
  diff_ops?: DiffOp[] | null;
  quote_ratio?: number | null;
  judgment_holding_snippet?: string | null;
}

/** 'Para 2, Line 1' | 'Heading: [ORDER], Line 4' | 'Unnumbered (Near Conclusion), Line 212' (same forms as the PDF). */
export function anchorText(a?: SourceAnchor | null): string {
  if (!a) return "";
  const line = a.line ? `Line ${a.line}` : "";
  const head = a.para ? `Para ${a.para}` : a.heading ? `Heading: [${a.heading}]` : a.relative ? `Unnumbered (${a.relative})` : "";
  return [head, line].filter(Boolean).join(", ");
}

/**
 * How a quote or summary is grounded in the judgment. Three shapes, never mixed:
 *  - a redline (words that differ) for Altered / Distorted quotes, rendered from structured ops as React text, never as HTML;
 *  - a side-by-side (counsel's summary beside the court's own passage) for a paraphrase, without any redline;
 *  - a compact green pill for a verbatim match.
 * The quote status is evidence for the reader; the card's verdict is decided elsewhere.
 */
export function QuoteDiffCard({ v }: { v: QuoteGrounding }) {
  const where = anchorText(v.source_anchor);
  if (v.diff_ops && v.diff_ops.length > 0) {
    return (
      <div className="mt-3 rounded-lg border border-stone-200 bg-white p-3 text-sm" data-testid="quote-redline">
        <p className="text-[11px] font-semibold uppercase tracking-wider text-stone-500">
          {v.quote_ratio != null && v.quote_ratio < 0.4 ? "Closest passage in the judgment" : "Quote compared with the judgment"}
          {where ? ` · ${where}` : ""}
        </p>
        <p className="mt-2 leading-relaxed">
          {v.diff_ops.map((o, i) => (
            <span
              key={i}
              className={cn(
                o.op === "del" && "diff-del rounded bg-red-100 px-1 text-red-700 line-through",
                o.op === "ins" && "diff-ins rounded bg-emerald-100 px-1 font-medium text-emerald-800 underline",
              )}
            >
              {o.text}{" "}
            </span>
          ))}
        </p>
        <p className="mt-2 text-[11px] text-stone-500">
          <span className="diff-del rounded bg-red-100 px-1 text-red-700 line-through">Red strikethrough</span> = omitted from the judgment ·{" "}
          <span className="diff-ins rounded bg-emerald-100 px-1 font-medium text-emerald-800 underline">Green underline</span> = added by counsel
        </p>
      </div>
    );
  }
  if (v.quotation_accuracy === "paraphrased" && v.judgment_holding_snippet) {
    return (
      <div className="mt-3 grid overflow-hidden rounded-lg border border-stone-200 text-sm sm:grid-cols-2" data-testid="quote-sidebyside">
        <div className="bg-stone-50 p-3">
          <p className="text-[11px] font-semibold uppercase tracking-wider text-stone-500">Counsel&apos;s summary</p>
          <p className="mt-1.5 leading-relaxed">{v.claim}</p>
        </div>
        <div className="border-t border-stone-200 bg-white p-3 sm:border-l sm:border-t-0">
          <p className="text-[11px] font-semibold uppercase tracking-wider text-stone-500">
            Court holding{where ? ` at ${where}` : ""}
          </p>
          <p className="mt-1.5 leading-relaxed">{v.judgment_holding_snippet}</p>
        </div>
      </div>
    );
  }
  if (v.quotation_accuracy === "verbatim" && where) {
    return (
      <p className="badge-green mt-3 inline-flex items-center rounded-full border px-3 py-0.5 text-xs font-semibold" data-testid="quote-verbatim">
        Verified Verbatim Match ({where})
      </p>
    );
  }
  return null;
}
