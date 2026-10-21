"use client";

import { motion } from "framer-motion";

const R = 52;
const C = 2 * Math.PI * R;

function bandColor(score: number) {
  if (score >= 80) return "var(--color-verified)";
  if (score >= 50) return "var(--color-misquoted)";
  return "var(--color-fabricated)";
}

/** Circular 0-100 meter. */
export function ScoreGauge({ score, label }: { score: number | null; label?: string }) {
  const pending = score === null;
  const s = Math.max(0, Math.min(100, score ?? 0));
  return (
    <div
      className="relative h-36 w-36"
      role="meter"
      aria-label="Citation Integrity Score"
      aria-valuemin={0}
      aria-valuemax={100}
      aria-valuenow={pending ? undefined : s}
      aria-valuetext={pending ? (label ?? "Score pending") : undefined}
    >
      <svg viewBox="0 0 120 120" className="h-full w-full -rotate-90">
        <circle cx="60" cy="60" r={R} fill="none" stroke="var(--color-line)" strokeWidth="10" />
        <motion.circle
          cx="60"
          cy="60"
          r={R}
          fill="none"
          stroke={pending ? "var(--color-line)" : bandColor(s)}
          strokeWidth="10"
          strokeLinecap="round"
          strokeDasharray={C}
          initial={{ strokeDashoffset: C }}
          animate={{ strokeDashoffset: C * (1 - s / 100) }}
          transition={{ duration: 0.9, ease: "easeOut" }}
        />
      </svg>
      <div className="absolute inset-0 flex flex-col items-center justify-center">
        {pending ? (
          <span className="px-3 text-center font-serif text-lg leading-tight text-stone-500">{label ?? "Score Pending"}</span>
        ) : (
          <>
            <span className="font-serif text-4xl">{s}</span>
            <span className="text-[11px] uppercase tracking-wider text-stone-500">of 100</span>
          </>
        )}
      </div>
    </div>
  );
}
