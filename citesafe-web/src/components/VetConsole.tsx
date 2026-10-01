"use client";

import { useEffect, useRef, useState } from "react";
import { motion } from "framer-motion";
import { FileText, LoaderCircle, Upload, X } from "lucide-react";
import { ApiError, vetCitation, vetStream } from "@/lib/api";
import { cn } from "@/lib/cn";
import type {
  RecheckValues,
  UnresolvedCitation,
  Verdict,
  VetEvent,
} from "@/lib/types";
import { type Item, VetResults } from "./VetResults";

const ALLOWED = [".pdf", ".docx", ".txt"];
const MAX_BYTES = 10 * 1024 * 1024;

interface Progress {
  current: number;
  total: number;
  name: string;
}

/** "Evaluating Maneka Gandhi v. Union of India..." -> "Maneka Gandhi v. Union of India". */
function nameFrom(message: string, fallback: string): string {
  const m = message.match(/^Evaluating (.*?)\.*$/);
  return m && m[1] ? m[1] : fallback;
}

export function VetConsole() {
  const [text, setText] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [dragging, setDragging] = useState(false);
  const [loading, setLoading] = useState(false);
  const [finished, setFinished] = useState(false);
  const [progress, setProgress] = useState<Progress | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [verdicts, setVerdicts] = useState<Item<Verdict>[]>([]);
  const [unresolved, setUnresolved] = useState<Item<UnresolvedCitation>[]>([]);
  const inputRef = useRef<HTMLInputElement>(null);
  const abortRef = useRef<AbortController | null>(null);
  const nextId = useRef(0);

  useEffect(() => () => abortRef.current?.abort(), []);

  function pick(f: File | undefined | null) {
    if (!f) return;
    const ext = f.name.slice(f.name.lastIndexOf(".")).toLowerCase();
    if (!ALLOWED.includes(ext)) {
      setError("Unsupported file type. Upload a PDF, DOCX or TXT file.");
      return;
    }
    if (f.size > MAX_BYTES) {
      setError("File is larger than 10 MB.");
      return;
    }
    setError(null);
    setFile(f);
  }

  async function run() {
    abortRef.current?.abort();
    const controller = new AbortController();
    abortRef.current = controller;
    setLoading(true);
    setFinished(false);
    setError(null);
    setVerdicts([]);
    setUnresolved([]);
    setProgress({ current: 0, total: 0, name: "" });
    let received = 0;
    let completed = false;
    let seen = 0;
    let expected = 0;

    const onEvent = (e: VetEvent) => {
      received += 1;
      switch (e.type) {
        case "progress":
          expected = e.total;
          setProgress({ current: e.current, total: e.total, name: nameFrom(e.message, e.citation) });
          break;
        case "citation_resolved":
          seen += 1;
          setVerdicts((v) => [...v, { ...e.data, id: `v${nextId.current++}` }]);
          break;
        case "citation_unresolved":
          seen += 1;
          setUnresolved((u) => [...u, { ...e, id: `u${nextId.current++}` }]);
          break;
        case "completed":
          completed = true;
          break;
        case "error":
          setError(e.message);
          break;
      }
    };

    try {
      await vetStream({ text, file }, onEvent, controller.signal);
      if (!completed && received > 0 && !error) {
        setError(`The connection ended early: ${seen} of ${expected} citations were returned. Vet again to retry.`);
      }
      setFinished(completed);
    } catch (e) {
      if (e instanceof DOMException && e.name === "AbortError") return;
      const base = e instanceof ApiError ? e.message : "Something went wrong. Please try again.";
      setError(
        received > 0 && expected > 0
          ? `${base} ${seen} of ${expected} citations were returned before it dropped; they are kept below. Vet again to retry.`
          : base,
      );
    } finally {
      if (abortRef.current === controller) {
        setLoading(false);
        setProgress(null);
      }
    }
  }

  function cancel() {
    abortRef.current?.abort();
    setLoading(false);
    setProgress(null);
  }

  /** Re-verify one citation a human has checked; null = success, string = message to show. */
  async function recheck(values: RecheckValues): Promise<{ verdict: Verdict } | string> {
    try {
      const res = await vetCitation(values);
      if (res.status === "resolved") return { verdict: res.data };
      return "Still could not be checked. Look for a typo in the name or citation and try again.";
    } catch (e) {
      return e instanceof ApiError ? e.message : "Something went wrong. Please try again.";
    }
  }

  async function recheckVerdict(id: string, values: RecheckValues): Promise<string | null> {
    const out = await recheck(values);
    if (typeof out === "string") return out;
    const before = verdicts.find((v) => v.id === id)?.verdict;
    setVerdicts((list) => list.map((v) => (v.id === id ? { ...out.verdict, id } : v)));
    // Re-checked but nothing changed: say so, so the person knows the check really ran.
    if (out.verdict.verdict === before && before === "FABRICATED_PRECEDENT") {
      return "Re-checked against IndianKanoon: still no matching judgment. Look for a typo in the case name or citation.";
    }
    if (out.verdict.verdict === before && before === "MISQUOTED_JUDGMENT") {
      return "Re-checked: the judgment still does not support this claim. If the claim misstates your brief, edit it and verify again.";
    }
    return null;
  }

  async function recheckUnresolved(id: string, values: RecheckValues): Promise<string | null> {
    const out = await recheck(values);
    if (typeof out === "string") return out;
    setUnresolved((list) => list.filter((u) => u.id !== id));
    setVerdicts((list) => [...list, { ...out.verdict, id: `v${nextId.current++}` }]);
    return null;
  }

  const canRun = !loading && (file !== null || text.trim().length > 0);

  return (
    <div id="console" className="scroll-mt-24">
      <div className="grid gap-4 md:grid-cols-2">
        <div
          onDragOver={(e) => {
            e.preventDefault();
            setDragging(true);
          }}
          onDragLeave={() => setDragging(false)}
          onDrop={(e) => {
            e.preventDefault();
            setDragging(false);
            pick(e.dataTransfer.files[0]);
          }}
          className={cn(
            "flex min-h-52 flex-col items-center justify-center rounded-2xl border border-dashed bg-stone-100/60 p-6 text-center transition-colors",
            dragging ? "border-stone-900 bg-stone-200/60" : "border-stone-300",
          )}
        >
          {file ? (
            <div className="flex items-center gap-2 rounded-full border border-stone-300 bg-white px-4 py-2 text-sm">
              <FileText size={16} />
              <span className="max-w-48 truncate">{file.name}</span>
              <button type="button" aria-label="Remove file" onClick={() => setFile(null)}>
                <X size={16} />
              </button>
            </div>
          ) : (
            <>
              <Upload className="text-stone-500" />
              <p className="mt-2 text-sm font-medium">Drag and drop a brief here</p>
              <p className="text-xs text-stone-500">PDF, DOCX or TXT, up to 10 MB</p>
              <button
                type="button"
                onClick={() => inputRef.current?.click()}
                className="mt-3 rounded-full border border-stone-300 bg-white px-4 py-1.5 text-sm hover:bg-stone-100"
              >
                Choose file
              </button>
            </>
          )}
          <input
            ref={inputRef}
            type="file"
            accept=".pdf,.docx,.txt"
            className="hidden"
            onChange={(e) => {
              pick(e.target.files?.[0]);
              e.target.value = "";
            }}
          />
          {file && <p className="mt-2 text-xs text-stone-500">The file is vetted instead of the pasted text.</p>}
        </div>

        <div>
          <label htmlFor="draft" className="sr-only">
            Paste your draft
          </label>
          <textarea
            id="draft"
            value={text}
            onChange={(e) => setText(e.target.value)}
            placeholder="Or paste the text of your brief, petition or written submissions…"
            className="h-52 w-full resize-y rounded-2xl border border-stone-300 bg-white p-4 text-sm outline-none focus:border-stone-900"
          />
        </div>
      </div>

      <div className="mt-4 flex flex-wrap items-center gap-3">
        <button
          type="button"
          onClick={run}
          disabled={!canRun}
          className="inline-flex items-center gap-2 rounded-full bg-[#111] px-6 py-3 text-sm font-medium text-white transition-transform hover:-translate-y-0.5 disabled:cursor-not-allowed disabled:opacity-50 disabled:hover:translate-y-0"
        >
          {loading && <LoaderCircle size={16} className="animate-spin" />}
          {loading ? "Vetting…" : "Vet Citations Now →"}
        </button>
        {loading && (
          <button type="button" onClick={cancel} className="text-sm text-stone-600 underline underline-offset-2">
            Cancel
          </button>
        )}
      </div>

      {loading && progress && <ProgressDashboard progress={progress} done={verdicts.length + unresolved.length} />}

      {error && (
        <p role="alert" className="mt-4 rounded-xl border border-[#FCA5A5] bg-[#FEE2E2] p-3 text-sm text-[#B91C1C]">
          {error}
        </p>
      )}

      <VetResults
        verdicts={verdicts}
        unresolved={unresolved}
        finished={finished}
        onRecheck={recheckVerdict}
        onRecheckUnresolved={recheckUnresolved}
      />
    </div>
  );
}

function ProgressDashboard({ progress, done }: { progress: Progress; done: number }) {
  const { current, total, name } = progress;
  const pct = total > 0 ? Math.min(100, Math.round((done / total) * 100)) : 0;
  return (
    <div className="mt-6" role="status" aria-live="polite">
      <div className="h-2 w-full overflow-hidden rounded-full bg-stone-200">
        <motion.div
          className={cn("h-full rounded-full bg-[#111]", total === 0 && "animate-pulse")}
          initial={false}
          animate={{ width: total === 0 ? "15%" : `${pct}%` }}
          transition={{ duration: 0.4, ease: "easeOut" }}
        />
      </div>
      <p className="mt-2 text-sm text-stone-600">
        {total === 0
          ? "Reading your brief and finding citations…"
          : `Vetting citation ${Math.max(1, current)} of ${total}${name ? `: ${name}` : ""} · ${pct}% complete`}
      </p>
    </div>
  );
}
