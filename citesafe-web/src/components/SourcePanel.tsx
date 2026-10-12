"use client";

import { Check, ChevronDown, Copy } from "lucide-react";
import {
  createContext,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
} from "react";
import { getSource } from "@/lib/api";
import { cn } from "@/lib/cn";
import type { RunSource, SourceTarget } from "@/lib/types";

/** Lets a card's "Mentioned in brief" reference open the drawer at that place. Absent (previews): references stay plain text. */
export const SourceNavContext = createContext<
  ((t: Omit<SourceTarget, "nonce">) => void) | null
>(null);
export const useOpenSource = () => useContext(SourceNavContext);

/** "Mentioned in brief: Page 4, Para 2, Line 7" -> {page: 4, para: 2, line: 7}; null when it carries no place at all. */
export function parseLocation(s: string): Omit<SourceTarget, "nonce"> | null {
  const num = (label: string) => {
    const m = new RegExp(`${label}\\s+(\\d+)`, "i").exec(s);
    return m ? Number(m[1]) : undefined;
  };
  const page = num("Page");
  const para = num("Para");
  const line = num("Line");
  return page === undefined && para === undefined && line === undefined
    ? null
    : { page, para, line };
}

const lineId = (page: number | null, para: number | null, line: number) =>
  `src-${page ?? 0}-${para ?? 0}-${line}`;

/** Read-only, numbered view of the text the run was submitted with (the pleading when a brief came with it). */
export function SourcePanel({
  runId,
  token,
  open,
  onToggle,
  target,
}: {
  runId: string;
  token: string;
  open: boolean;
  onToggle: () => void;
  target: SourceTarget | null;
}) {
  const [source, setSource] = useState<{
    runId: string;
    data: RunSource;
  } | null>(null);
  const [failed, setFailed] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);
  const [cleared, setCleared] = useState(0);
  const requested = useRef<string | null>(null);

  useEffect(() => {
    if (!open || requested.current === runId) return;
    requested.current = runId;
    getSource(token, runId)
      .then((data) => setSource({ runId, data }))
      .catch(() => {
        requested.current = null;
        setFailed(runId);
      });
  }, [open, runId, token]);

  const data = source && source.runId === runId ? source.data : null;
  const error = failed === runId;

  const targetId = useMemo(() => {
    if (!data || !target) return null;
    const pg =
      data.pages.find((p) => p.page === (target.page ?? data.pages[0]?.page)) ??
      data.pages[0];
    const para =
      pg?.paragraphs.find(
        (q) => q.para === (target.para ?? pg.paragraphs[0]?.para),
      ) ?? pg?.paragraphs[0];
    if (!pg || !para) return null;
    return lineId(
      pg.page,
      para.para,
      Math.min(Math.max(target.line ?? 1, 1), para.lines.length),
    );
  }, [data, target]);
  const lit = targetId && target && target.nonce !== cleared ? targetId : null;

  useEffect(() => {
    if (!open || !targetId || !target) return;
    const nonce = target.nonce;
    const raf = requestAnimationFrame(() =>
      document
        .getElementById(targetId)
        ?.scrollIntoView({ block: "center", behavior: "smooth" }),
    );
    const t = setTimeout(() => setCleared(nonce), 4000);
    return () => {
      cancelAnimationFrame(raf);
      clearTimeout(t);
    };
  }, [open, targetId, target]);

  const label = data?.kind === "brief" ? "Original Pleading" : "Original Brief";
  return (
    <section
      className="mt-6 rounded-xl border border-stone-200 bg-white"
      data-testid="source-panel"
    >
      <button
        type="button"
        onClick={onToggle}
        aria-expanded={open}
        className="flex w-full items-center justify-between gap-2 px-4 py-3 text-left text-sm font-medium text-ink"
      >
        <span>View Original Brief / Pleading</span>
        <ChevronDown
          size={16}
          aria-hidden
          className={cn("transition-transform", open && "rotate-180")}
        />
      </button>
      {open && (
        <div className="border-t border-stone-200">
          {error && (
            <p className="p-4 text-sm text-stone-600">
              Could not load the original text. Close and reopen to try again.
            </p>
          )}
          {!error && !data && (
            <div
              className="m-4 h-24 animate-pulse rounded-lg bg-stone-200/60"
              aria-label="Loading"
            />
          )}
          {data && (
            <>
              <div className="flex flex-wrap items-center justify-between gap-2 border-b border-stone-100 px-4 py-2">
                <p className="text-xs text-stone-500">
                  {label}, read-only. Numbers match the &ldquo;Mentioned in
                  brief&rdquo; references.
                  {data.legacy &&
                    " Saved before page numbering: older Page references may not line up."}
                </p>
                <button
                  type="button"
                  className="inline-flex items-center gap-1.5 rounded-md border border-stone-300 px-2.5 py-1 text-xs font-medium hover:bg-stone-50"
                  onClick={() => {
                    void navigator.clipboard
                      ?.writeText(data.text)
                      .then(() => {
                        setCopied(true);
                        setTimeout(() => setCopied(false), 2000);
                      })
                      .catch(() => undefined);
                  }}
                >
                  {copied ? (
                    <Check size={13} aria-hidden />
                  ) : (
                    <Copy size={13} aria-hidden />
                  )}
                  {copied ? "Copied" : "Copy Full Brief"}
                </button>
              </div>
              <div className="max-h-[28rem] overflow-auto px-4 py-3 font-mono text-[12px] leading-relaxed text-stone-800">
                {data.pages.map((pg) => (
                  <div key={pg.page ?? 0} className="mb-4">
                    {pg.page !== null && (
                      <p className="sticky top-0 bg-white py-1 text-[11px] font-semibold uppercase tracking-wider text-stone-500">
                        Page {pg.page}
                      </p>
                    )}
                    {pg.paragraphs.map((q) => (
                      <div key={q.para ?? 0} className="mb-2 flex gap-3">
                        <span className="w-8 shrink-0 select-none text-right text-[10px] text-stone-400">
                          {q.para !== null ? `P${q.para}` : ""}
                        </span>
                        <div className="min-w-0 flex-1">
                          {q.lines.map((ln, i) => {
                            const id = lineId(pg.page, q.para, i + 1);
                            return (
                              <div
                                key={id}
                                id={id}
                                className={cn(
                                  "flex gap-2 rounded px-1",
                                  lit === id && "bg-amber-100",
                                )}
                              >
                                <span className="w-6 shrink-0 select-none text-right text-[10px] text-stone-400">
                                  {i + 1}
                                </span>
                                <span className="whitespace-pre-wrap break-words">
                                  {ln || " "}
                                </span>
                              </div>
                            );
                          })}
                        </div>
                      </div>
                    ))}
                  </div>
                ))}
              </div>
            </>
          )}
        </div>
      )}
    </section>
  );
}
