"use client";

import { useState } from "react";
import { LoaderCircle, PencilLine } from "lucide-react";
import type { RecheckValues } from "@/lib/types";

const FIELD =
  "w-full rounded-lg border border-stone-300 bg-white p-2 text-sm outline-none focus:border-stone-900";

/**
 * Human in the loop: a person looks at a flagged citation, fixes a typo in the case name, citation or
 * claim, and asks for it to be verified again. `onVerify` resolves to an error message, or null on success.
 */
export function RecheckPanel({
  initial,
  prompt,
  onVerify,
}: {
  initial: RecheckValues;
  prompt: string;
  onVerify: (values: RecheckValues) => Promise<string | null>;
}) {
  const [open, setOpen] = useState(false);
  const [values, setValues] = useState<RecheckValues>(initial);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<string | null>(null);

  async function submit() {
    setBusy(true);
    setMessage(null);
    const err = await onVerify(values);
    setBusy(false);
    if (err) setMessage(err);
    else setOpen(false);
  }

  const set = (k: keyof RecheckValues) => (e: { target: { value: string } }) =>
    setValues((v) => ({ ...v, [k]: e.target.value }));
  const canSubmit = !busy && (values.case_name.trim() !== "" || values.reporter.trim() !== "");

  return (
    <div className="mt-4 border-t border-stone-200 pt-3">
      <button
        type="button"
        onClick={() => setOpen((o) => !o)}
        aria-expanded={open}
        className="inline-flex items-center gap-1.5 text-sm font-medium text-stone-700 underline underline-offset-2"
      >
        <PencilLine size={14} aria-hidden /> {open ? "Close" : "Check and verify again"}
      </button>
      {open && (
        <div className="mt-3 space-y-3">
          <p className="text-sm text-stone-600">{prompt}</p>
          <label className="block text-xs font-medium text-stone-600">
            Case name
            <input value={values.case_name} onChange={set("case_name")} maxLength={300} className={FIELD} />
          </label>
          <label className="block text-xs font-medium text-stone-600">
            Citation
            <input value={values.reporter} onChange={set("reporter")} maxLength={200} className={FIELD} />
          </label>
          <label className="block text-xs font-medium text-stone-600">
            What your brief says about it
            <textarea value={values.claim} onChange={set("claim")} maxLength={3000} rows={3} className={FIELD} />
          </label>
          <button
            type="button"
            onClick={submit}
            disabled={!canSubmit}
            className="inline-flex items-center gap-2 rounded-full bg-[#111] px-5 py-2 text-sm font-medium text-white disabled:opacity-50"
          >
            {busy && <LoaderCircle size={14} className="animate-spin" />}
            {busy ? "Verifying…" : "Verify again"}
          </button>
          {message && (
            <p role="status" className="rounded-lg border border-[#FCD34D] bg-[#FEF3C7] p-2 text-sm text-[#B45309]">
              {message}
            </p>
          )}
        </div>
      )}
    </div>
  );
}
