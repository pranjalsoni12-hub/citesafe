"use client";

import Link from "next/link";
import { X } from "lucide-react";
import { useEffect } from "react";

export interface QuotaInfo {
  needed: number;
  available: number;
  citations: number;
}

/** Shown when a brief needs more drafts than the user has. Nothing was spent and no work was started. */
export function QuotaModal({ info, onClose }: { info: QuotaInfo; onClose: () => void }) {
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  return (
    <div
      className="fixed inset-0 z-[60] flex items-center justify-center bg-black/40 p-4"
      role="dialog"
      aria-modal="true"
      aria-labelledby="quota-title"
      onClick={onClose}
    >
      <div className="relative w-full max-w-md rounded-2xl bg-white p-7 shadow-xl" onClick={(e) => e.stopPropagation()}>
        <button type="button" onClick={onClose} aria-label="Close" className="absolute right-4 top-4 text-stone-500">
          <X size={18} />
        </button>
        <h2 id="quota-title" className="text-2xl text-ink">
          You need more drafts
        </h2>
        <p className="mt-3 text-stone-700">
          This brief has <b>{info.citations}</b> unique citation{info.citations === 1 ? "" : "s"}. One draft covers up to
          10 unique citations, so it needs <b>{info.needed}</b> draft{info.needed === 1 ? "" : "s"}. You have{" "}
          <b>{info.available}</b>.
        </p>
        <p className="mt-2 text-sm text-stone-500">
          Nothing was used and no citations were checked. Paid plans are not live yet: get in touch and we will set you
          up.
        </p>
        <div className="mt-6 flex flex-wrap gap-3">
          <Link href="/pricing" className="rounded-full bg-[#111] px-5 py-2.5 text-sm font-medium text-white">
            See pricing
          </Link>
          <Link href="/contact" className="rounded-full border border-stone-300 px-5 py-2.5 text-sm hover:bg-stone-100">
            Contact us
          </Link>
          <button type="button" onClick={onClose} className="px-2 py-2.5 text-sm text-stone-600 underline">
            Edit my brief
          </button>
        </div>
      </div>
    </div>
  );
}
