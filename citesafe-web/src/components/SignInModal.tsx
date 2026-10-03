"use client";

import { X } from "lucide-react";
import { useEffect } from "react";
import { GoogleSignInButton } from "./GoogleSignInButton";

/** Asked for only when the user presses Run Verification without a session. Their file stays where it is. */
export function SignInModal({ onClose }: { onClose: () => void }) {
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
      aria-labelledby="signin-title"
      onClick={onClose}
    >
      <div className="relative w-full max-w-md rounded-2xl bg-white p-7 shadow-xl" onClick={(e) => e.stopPropagation()}>
        <button type="button" onClick={onClose} aria-label="Close" className="absolute right-4 top-4 text-stone-500">
          <X size={18} />
        </button>
        <h2 id="signin-title" className="text-2xl text-ink">
          Sign in to continue
        </h2>
        <p className="mt-3 text-stone-700">Sign in to run your verification and secure your report.</p>
        <p className="mt-1 text-sm text-stone-500">Your first draft is free. Your file is kept; you won&apos;t need to upload it again.</p>
        <div className="mt-5">
          <GoogleSignInButton size="large" />
        </div>
      </div>
    </div>
  );
}
