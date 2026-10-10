"use client";

import { useState, type FormEvent } from "react";
import { LoaderCircle } from "lucide-react";
import { ApiError, contact } from "@/lib/api";

const EMAIL_RE = /^[^@\s]+@[^@\s]+\.[^@\s]+$/;
const FIELD = "w-full rounded-xl border border-stone-300 bg-white p-3 text-sm outline-none focus:border-stone-900";

export function ContactForm() {
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [sent, setSent] = useState(false);

  async function submit(e: FormEvent) {
    e.preventDefault();
    setError(null);
    if (!name.trim() || !message.trim()) return setError("Please enter your name and a message.");
    if (!EMAIL_RE.test(email.trim())) return setError("Please enter a valid email address.");
    setBusy(true);
    try {
      await contact({ name: name.trim(), email: email.trim(), message: message.trim() });
      setSent(true);
      setName("");
      setEmail("");
      setMessage("");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Something went wrong. Please try again.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <form onSubmit={submit} className="space-y-4" noValidate>
      <p className="rounded-xl border border-[#FCD34D] bg-[#FEF3C7] p-3 text-sm">
        Do not paste privileged material, briefs or client details here: inquiries are stored so we can reply.
      </p>
      <div>
        <label htmlFor="c-name" className="mb-1 block text-sm font-medium">Name</label>
        <input id="c-name" value={name} onChange={(e) => setName(e.target.value)} maxLength={200} className={FIELD} />
      </div>
      <div>
        <label htmlFor="c-email" className="mb-1 block text-sm font-medium">Email</label>
        <input id="c-email" type="email" value={email} onChange={(e) => setEmail(e.target.value)} maxLength={320} className={FIELD} />
      </div>
      <div>
        <label htmlFor="c-msg" className="mb-1 block text-sm font-medium">Query / Brief Reference</label>
        <textarea id="c-msg" value={message} onChange={(e) => setMessage(e.target.value)} maxLength={5000} rows={6} className={FIELD} />
      </div>
      <button
        type="submit"
        disabled={busy}
        className="inline-flex items-center gap-2 rounded-full bg-[#111] px-6 py-3 text-sm font-medium text-white disabled:opacity-50"
      >
        {busy && <LoaderCircle size={16} className="animate-spin" />}
        Send inquiry
      </button>
      {error && (
        <p role="alert" className="rounded-xl border border-[#FCA5A5] bg-[#FEE2E2] p-3 text-sm text-[#B91C1C]">
          {error}
        </p>
      )}
      {sent && (
        <p role="status" className="rounded-xl border border-[#86EFAC] bg-[#DCFCE7] p-3 text-sm text-[#15803D]">
          Thank you. Your inquiry has been received.
        </p>
      )}
    </form>
  );
}
