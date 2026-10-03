"use client";

import { useEffect, useState } from "react";
import { motion, AnimatePresence } from "framer-motion";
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

/** Slide-over list of past verified briefs: open one, delete one, or wipe the Mem0 memory. */
export function HistoryDrawer({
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
    if (!open) return;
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
        else setError(e instanceof ApiError ? e.message : "Could not load your history.");
      });
    return () => {
      live = false;
    };
  }, [open, token, onUnauthorized]);

  async function remove(id: string) {
    try {
      await deleteRun(token, id);
      setRuns((r) => (r ? r.filter((x) => x.run_id !== id) : r));
      onDeleted(id);
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Could not delete that brief.");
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
        <>
          <motion.div
            className="fixed inset-0 z-[55] bg-black/30"
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            exit={{ opacity: 0 }}
            onClick={onClose}
          />
          <motion.aside
            role="dialog"
            aria-label="Past verified briefs"
            className="fixed right-0 top-0 z-[56] flex h-full w-full max-w-md flex-col bg-stone-50 shadow-2xl"
            initial={{ x: "100%" }}
            animate={{ x: 0 }}
            exit={{ x: "100%" }}
            transition={{ type: "tween", duration: 0.25 }}
          >
            <div className="flex items-center justify-between border-b border-stone-200 px-5 py-4">
              <h2 className="flex items-center gap-2 text-xl text-ink">
                <History size={18} aria-hidden /> Past verified briefs
              </h2>
              <button type="button" onClick={onClose} aria-label="Close history">
                <X size={20} />
              </button>
            </div>

            <div className="flex-1 overflow-y-auto px-5 py-4">
              {error && <p role="alert" className="mb-3 text-sm text-[#B91C1C]">{error}</p>}
              {runs === null && !error && <p className="text-sm text-stone-500">Loading…</p>}
              {runs?.length === 0 && (
                <p className="text-sm text-stone-600">
                  Nothing here yet. Briefs you verify are saved (encrypted) so you can reopen them any time.
                </p>
              )}
              <ul className="space-y-3">
                {runs?.map((r) => (
                  <li
                    key={r.run_id}
                    className={cn(
                      "rounded-xl border bg-white p-4",
                      r.run_id === activeId ? "border-stone-900" : "border-stone-200",
                    )}
                  >
                    <button type="button" onClick={() => onOpen(r.run_id)} className="block w-full text-left">
                      <p className="line-clamp-2 font-medium text-ink">{r.title}</p>
                      <p className="mt-1 text-xs text-stone-500">
                        {when(r.created_at)} · {r.citations_total} citation{r.citations_total === 1 ? "" : "s"}
                        {r.domain ? ` · ${r.domain}` : ""}
                      </p>
                      <p className="mt-2 flex flex-wrap items-center gap-2 text-xs">
                        {r.status === "completed" ? (
                          <span className="rounded-full bg-stone-900 px-2 py-0.5 font-semibold text-white">
                            {r.score}/100
                          </span>
                        ) : (
                          <span className="rounded-full bg-[#FEF3C7] px-2 py-0.5 font-semibold text-[#B45309]">
                            {r.status === "running" ? "In progress" : r.status}
                          </span>
                        )}
                        <span className="text-[#15803D]">{r.counts.good} verified</span>
                        <span className="text-[#B45309]">{r.counts.misquoted} misquoted</span>
                        <span className="text-[#B91C1C]">{r.counts.fabricated} fabricated</span>
                      </p>
                    </button>
                    <button
                      type="button"
                      onClick={() => remove(r.run_id)}
                      className="mt-3 inline-flex items-center gap-1 text-xs text-stone-500 hover:text-[#B91C1C]"
                    >
                      <Trash2 size={13} aria-hidden /> Delete
                    </button>
                  </li>
                ))}
              </ul>
            </div>

            <div className="border-t border-stone-200 px-5 py-4 text-xs text-stone-500">
              <p>
                Saved briefs are encrypted at rest and visible only to you. CiteSafe also keeps a short memory of the
                courts and precedents you check (never your brief text) to personalise your dashboard.
              </p>
              <button type="button" onClick={forget} className="mt-2 underline">
                Forget my memory
              </button>
              {note && <span className="ml-2">{note}</span>}
            </div>
          </motion.aside>
        </>
      )}
    </AnimatePresence>
  );
}
