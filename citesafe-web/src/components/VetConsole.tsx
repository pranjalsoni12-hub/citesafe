"use client";

import { useRef, useState } from "react";
import { FileText, LoaderCircle, Upload, X } from "lucide-react";
import { ApiError, vet } from "@/lib/api";
import { cn } from "@/lib/cn";
import type { VetResponse } from "@/lib/types";
import { VetResults } from "./VetResults";

const ALLOWED = [".pdf", ".docx", ".txt"];
const MAX_BYTES = 10 * 1024 * 1024;

export function VetConsole() {
  const [text, setText] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [dragging, setDragging] = useState(false);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<VetResponse | null>(null);
  const inputRef = useRef<HTMLInputElement>(null);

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
    setLoading(true);
    setError(null);
    try {
      setResult(await vet({ text, file }));
    } catch (e) {
      setResult(null);
      setError(e instanceof ApiError ? e.message : "Something went wrong. Please try again.");
    } finally {
      setLoading(false);
    }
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

      <button
        type="button"
        onClick={run}
        disabled={!canRun}
        className="mt-4 inline-flex items-center gap-2 rounded-full bg-[#111] px-6 py-3 text-sm font-medium text-white transition-transform hover:-translate-y-0.5 disabled:cursor-not-allowed disabled:opacity-50 disabled:hover:translate-y-0"
      >
        {loading && <LoaderCircle size={16} className="animate-spin" />}
        {loading ? "Checking against IndianKanoon…" : "Vet Citations Now →"}
      </button>

      {error && (
        <p role="alert" className="mt-4 rounded-xl border border-[#FCA5A5] bg-[#FEE2E2] p-3 text-sm text-[#B91C1C]">
          {error}
        </p>
      )}

      {result && <VetResults data={result} />}
    </div>
  );
}
