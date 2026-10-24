"use client";

import { useState } from "react";
import { cn } from "@/lib/cn";
import { LABELS } from "@/lib/labels";
import type { DiffOp, SourceAnchor } from "@/lib/types";

export interface QuoteGrounding {
  claim: string;
  quotation_accuracy?: string | null;
  source_anchor?: SourceAnchor | null;
  diff_ops?: DiffOp[] | null;
  quote_ratio?: number | null;
  judgment_holding_snippet?: string | null;
  /** The calm helper for a paraphrase in quotation marks (shown under the excerpt). */
  quote_note?: string | null;
}

/** 'Para 2, Line 1' | 'Heading: [ORDER], Line 4' | 'Unnumbered (Near Conclusion), Line 212' (same forms as the PDF). */
export function anchorText(a?: SourceAnchor | null): string {
  if (!a) return "";
  const line = a.line ? `Line ${a.line}` : "";
  const head = a.para ? `Para ${a.para}` : a.heading ? `Heading: [${a.heading}]` : a.relative ? `Unnumbered (${a.relative})` : "";
  return [head, line].filter(Boolean).join(", ");
}

const join = (ops: DiffOp[], drop: DiffOp["op"]) =>
  ops
    .filter((o) => o.op !== drop)
    .map((o) => o.text)
    .join(" ")
    .replace(/\s+/g, " ")
    .trim();

/** "2 changes: 'narrow or' omitted; 'a' added" (same wording as the PDF: src/diff_engine.py change_summary). */
export function changeSummary(ops: DiffOp[], limit = 4): string {
  const changes = ops.filter((o) => (o.op === "del" || o.op === "ins") && o.text.trim()).map((o) => [o.op, o.text.replace(/\s+/g, " ").trim()] as const);
  if (changes.length === 0) return "";
  const parts = changes.slice(0, limit).map(([op, t]) => `'${t}' ${op === "del" ? "omitted" : "added"}`);
  const more = changes.length > limit ? `; and ${changes.length - limit} more` : "";
  return `${changes.length} change${changes.length === 1 ? "" : "s"}: ${parts.join("; ")}${more}`;
}

/** Words that differ between the quote and the judgment. */
const changedWords = (ops: DiffOp[]) =>
  ops.filter((o) => o.op !== "equal").reduce((n, o) => n + o.text.split(/\s+/).filter(Boolean).length, 0);

/**
 * Altered / Distorted quote: what counsel quoted, what the court held, and a one-line change summary; the word-by-word redline is open at once
 * when only a few words changed (a busy reader sees it without a click) and on request otherwise. Rendered from structured ops as React text,
 * never as HTML.
 */
function RedlineDisclosure({ v, ops, where }: { v: QuoteGrounding; ops: DiffOp[]; where: string }) {
  const [open, setOpen] = useState(changedWords(ops) <= 8);
  const summary = changeSummary(ops);
  const closest = v.quote_ratio != null && v.quote_ratio < 0.4;
  const quoted = join(ops, "del"); // words as counsel wrote them: shared + added
  const held = v.judgment_holding_snippet || join(ops, "ins"); // the court's words: shared + omitted
  return (
    <div className="mt-3 rounded-lg border border-stone-200 bg-white p-3 text-sm" data-testid="quote-compare">
      <p className="text-[11px] font-semibold uppercase tracking-wider text-stone-500">
        {closest ? "Closest passage in the judgment" : "Quote compared with the judgment"}
      </p>
      <p className="mt-2 leading-relaxed">
        <span className="font-semibold">Counsel Quoted:</span> &ldquo;{quoted}&rdquo;
      </p>
      <p className="mt-2 leading-relaxed">
        <span className="font-semibold">Court Actually Held{where ? ` (${where})` : ""}:</span> &ldquo;{held}&rdquo;
      </p>
      {summary && !closest && (
        <p className="mt-2 text-sm font-semibold text-slate-900" data-testid="redline-summary">
          {summary}
        </p>
      )}
      <p className="mt-2 text-xs text-stone-600">
        {closest
          ? "No passage in the judgment closely matches these words; this is the nearest one. Check the quotation before relying on it."
          : "Some words in the quotation differ from the judgment. The sense may be the same, but a quotation must be verbatim."}
      </p>
      <button
        type="button"
        onClick={() => setOpen((o) => !o)}
        aria-expanded={open}
        data-testid="redline-toggle"
        className="mt-2 text-xs font-semibold text-stone-700 underline-offset-2 hover:underline"
      >
        {open ? "▴ Hide Word-by-Word Redline" : "▾ Show Word-by-Word Redline"}
      </button>
      {open && (
        <div className="mt-2 rounded-md border border-stone-200 bg-stone-50 p-3" data-testid="quote-redline">
          <p className="leading-relaxed">
            {ops.map((o, i) => (
              <span
                key={i}
                className={cn(
                  o.op === "del" && "diff-del rounded bg-red-50 px-1 text-red-800 line-through decoration-red-600 decoration-2",
                  o.op === "ins" && "diff-ins rounded bg-emerald-50 px-1 font-semibold text-emerald-900",
                )}
              >
                {o.text}{" "}
              </span>
            ))}
          </p>
          <p className="mt-2 text-[11px] text-stone-500">
            <span className="diff-del rounded bg-red-50 px-1 text-red-800 line-through decoration-red-600 decoration-2">Red strikethrough</span> = in
            the judgment, missing from your quote ·{" "}
            <span className="diff-ins rounded bg-emerald-50 px-1 font-semibold text-emerald-900">Green</span> = in your quote, not in the judgment
          </p>
        </div>
      )}
    </div>
  );
}

/**
 * How a quote or summary is grounded in the judgment. Three shapes, never mixed:
 *  - a redline (words that differ) for Altered / Distorted quotes, rendered from structured ops as React text, never as HTML;
 *  - one excerpt box (the court's own passage, with its paragraph) for a paraphrase, without any redline;
 *  - a compact green pill for a verbatim match.
 * The quote status is evidence for the reader; the card's verdict is decided elsewhere.
 */
export function QuoteDiffCard({ v }: { v: QuoteGrounding }) {
  const where = anchorText(v.source_anchor);
  if (v.diff_ops && v.diff_ops.length > 0) return <RedlineDisclosure v={v} ops={v.diff_ops} where={where} />;
  if (v.quotation_accuracy === "paraphrased" && v.judgment_holding_snippet) {
    // ONE highlight box with the court's own words: "Claimed in brief" is already shown once above (no counsel's-summary column)
    return (
      <div className="mt-3 rounded-lg border border-emerald-200 border-l-4 border-l-emerald-600 bg-emerald-50/60 p-3 text-sm" data-testid="quote-excerpt">
        <p className="text-[11px] font-semibold uppercase tracking-wider text-emerald-900">
          {LABELS.EXCERPT}
          {where ? ` (${where})` : ""}
        </p>
        <p className="mt-1.5 leading-relaxed text-slate-900">&ldquo;{v.judgment_holding_snippet}&rdquo;</p>
        {v.quote_note && <p className="mt-2 text-xs text-stone-600">{v.quote_note}</p>}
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
