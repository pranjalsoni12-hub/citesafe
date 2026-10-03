"use client";

import { useEffect, useState } from "react";
import { AnimatePresence, motion } from "framer-motion";
import { History, Trash2, X } from "lucide-react";
import { ApiError, deleteRun, forgetMemory, listHistory } from "@/lib/api";
import { cn } from "@/lib/cn";
import type { Run } from "@/lib/types";

function when(iso: string): string {
  const d = new Date(iso.includes("T") ? iso : iso.replace(" ", "T") + "Z");
  return Number.isNaN(d.getTime())
    ? iso
    : d.toLocaleString("en-GB", { day: "2-digit", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit" });
}

function ScoreBadge({ run }: { run: Run }) {
  if (run.status === "running") {
    return <span className="rounded-full bg-[#FEF3C7] px-2.5 py-0.5 text-xs font-semibold text-[#B45309]">In progress</span>;
  }
  if (run.status !== "completed") {
    return <span className="rounded-full bg-[#FEF3C7] px-2.5 py-0.5 text-xs font-semibold text-[#B45309]">{run.status}</span>;
  }
  if (run.score == null) {
    return <span className="rounded-full bg-stone-100 px-2.5 py-0.5 text-xs font-semibold text-stone-600 ring-1 ring-stone-200">No score</span>;
  }
  const tone = run.score >= 80 ? "bg-[#DCFCE7] text-[#15803D]" : run.score >= 50 ? "bg-[#FEF3C7] text-[#B45309]" : "bg-[#FEE2E2] text-[#B91C1C]";
  return <span className={cn("rounded-full px-2.5 py-0.5 text-xs font-semibold", tone)}>{run.score}/100</span>;
}

/** Past reports as a table in a modal: pick a row to open that report in full. */
export function ReportsTable({
  open,
  token,
  activeId,
  onClose,
  onOpen,
  onDeleted,
  onUnauthorized,
}: {
  open: boolean;
  token: string;
  activeId: string | null;
  onClose: () => void;
  onOpen: (id: string) => void;
  onDeleted: (id: string) => void;
  onUnauthorized: () => void;
}) {
  const [runs, setRuns] = useState<Run[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);

  useEffect(() => {
    if (!open || !token) return;
    let live = true;
    listHistory(token)
      .then(({ runs: list }) => {
        if (!live) return;
        setError(null);
        setRuns(list);
      })
      .catch((e) => {
        if (!live) return;
        if (e instanceof ApiError && e.status === 401) onUnauthorized();
        else setError(e instanceof ApiError ? e.message : "Could not load your reports.");
      });
    return () => {
      live = false;
    };
  }, [open, token, onUnauthorized]);

  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, onClose]);

  async function remove(id: string) {
    try {
      await deleteRun(token, id);
      setRuns((r) => (r ? r.filter((x) => x.run_id !== id) : r));
      onDeleted(id);
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Could not delete that report.");
    }
  }

  async function forget() {
    try {
      const r = await forgetMemory(token);
      setNote(r.status === "deleted" ? "Your memory was cleared." : "Memory is not available right now.");
    } catch {
      setNote("Could not clear memory.");
    }
  }

  return (
    <AnimatePresence>
      {open && (
        <motion.div
          className="fixed inset-0 z-[55] flex items-center justify-center bg-black/35 p-4"
          initial={{ opacity: 0 }}
          animate={{ opacity: 1 }}
          exit={{ opacity: 0 }}
          onClick={onClose}
        >
          <motion.div
            role="dialog"
            aria-modal="true"
            aria-label="Past reports"
            className="flex max-h-[85vh] w-full max-w-4xl flex-col rounded-2xl bg-white shadow-2xl"
            initial={{ y: 12, opacity: 0 }}
            animate={{ y: 0, opacity: 1 }}
            exit={{ y: 12, opacity: 0 }}
            transition={{ duration: 0.2 }}
            onClick={(e) => e.stopPropagation()}
          >
            <div className="flex items-center justify-between border-b border-stone-200 px-6 py-4">
              <h2 className="flex items-center gap-2 text-xl text-ink">
                <History size={18} aria-hidden /> Past Reports
              </h2>
              <button type="button" onClick={onClose} aria-label="Close past reports">
                <X size={20} />
              </button>
            </div>

            <div className="flex-1 overflow-auto px-2 py-2 sm:px-4">
              {error && <p role="alert" className="m-3 text-sm text-[#B91C1C]">{error}</p>}
              {runs === null && !error && <p className="m-3 text-sm text-stone-500">Loading…</p>}
              {runs?.length === 0 && (
                <p className="m-3 text-sm text-stone-600">
                  Nothing here yet. Reports you run are saved (encrypted) so you can reopen them any time.
                </p>
              )}
              {runs && runs.length > 0 && (
                <table className="w-full min-w-[40rem] text-left text-sm">
                  <thead className="text-xs uppercase tracking-wide text-stone-500">
                    <tr>
                      <th className="px-3 py-2 font-medium">Date / Time</th>
                      <th className="px-3 py-2 font-medium">Source / Title</th>
                      <th className="px-3 py-2 text-right font-medium">Citations Checked</th>
                      <th className="px-3 py-2 font-medium">Integrity Score</th>
                      <th className="px-3 py-2 text-right font-medium">Actions</th>
                    </tr>
                  </thead>
                  <tbody>
                    {runs.map((r) => (
                      <tr
                        key={r.run_id}
                        onClick={() => onOpen(r.run_id)}
                        className={cn(
                          "cursor-pointer border-t border-stone-100 hover:bg-stone-50",
                          r.run_id === activeId && "bg-stone-50",
                        )}
                      >
                        <td className="whitespace-nowrap px-3 py-3 text-stone-600">{when(r.created_at)}</td>
                        <td className="max-w-xs px-3 py-3">
                          <span className="line-clamp-2 font-medium text-ink">{r.title}</span>
                        </td>
                        <td className="px-3 py-3 text-right tabular-nums">{r.citations_total}</td>
                        <td className="px-3 py-3">
                          <ScoreBadge run={r} />
                        </td>
                        <td className="whitespace-nowrap px-3 py-3 text-right" onClick={(e) => e.stopPropagation()}>
                          <button
                            type="button"
                            onClick={() => onOpen(r.run_id)}
                            className="rounded-full border border-stone-300 px-3 py-1 text-xs font-medium hover:bg-stone-100"
                          >
                            View Details
                          </button>
                          <button
                            type="button"
                            onClick={() => remove(r.run_id)}
                            aria-label="Delete report"
                            className="ml-2 inline-flex align-middle text-stone-400 hover:text-[#B91C1C]"
                          >
                            <Trash2 size={15} aria-hidden />
                          </button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
            </div>

            <div className="border-t border-stone-200 px-6 py-4 text-xs text-stone-500">
              <p>
                Saved reports are encrypted at rest and visible only to you. CiteSafe also keeps a short memory of the
                courts and precedents you check (never your brief text) to personalise your dashboard.
              </p>
              <button type="button" onClick={forget} className="mt-2 underline">
                Forget my memory
              </button>
              {note && <span className="ml-2">{note}</span>}
            </div>
          </motion.div>
        </motion.div>
      )}
    </AnimatePresence>
  );
}
