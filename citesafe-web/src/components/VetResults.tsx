"use client";

import { motion } from "framer-motion";
import { TriangleAlert } from "lucide-react";
import { cn } from "@/lib/cn";
import { VERDICT_META, VERDICT_STYLE } from "@/lib/content";
import type { VerdictKind, VetResponse } from "@/lib/types";
import { ScoreGauge } from "./ScoreGauge";
import { VerdictCard } from "./VerdictCard";

const list = { hidden: {}, show: { transition: { staggerChildren: 0.08 } } };
const item = { hidden: { opacity: 0, y: 10 }, show: { opacity: 1, y: 0, transition: { duration: 0.3 } } };

export function VetResults({ data }: { data: VetResponse }) {
  const counters: { kind: VerdictKind; n: number }[] = [
    { kind: "VERIFIED_GOOD_LAW", n: data.counts.verified },
    { kind: "MISQUOTED_JUDGMENT", n: data.counts.misquoted },
    { kind: "FABRICATED_PRECEDENT", n: data.counts.fabricated },
  ];
  const checked = data.verdicts.length;
  const total = checked + data.unresolved.length;

  return (
    <motion.section
      aria-label="Vetting results"
      className="mt-8 space-y-6"
      variants={list}
      initial="hidden"
      animate="show"
    >
      <motion.div variants={item} className="border-y border-stone-200 py-8">
        <div className="flex flex-col items-center gap-6 sm:flex-row">
          <ScoreGauge score={data.score} />
          <div className="w-full flex-1">
            <h2 className="text-xl font-semibold">Citation Integrity Score</h2>
            <p className="mt-1 text-sm text-stone-500">
              {total === 0
                ? "No citations were detected in this text."
                : `Based on ${checked} of ${total} citation${total === 1 ? "" : "s"} checked.`}
            </p>
            <div className="mt-4 grid grid-cols-3 gap-3">
              {counters.map(({ kind, n }) => (
                <div key={kind} className={cn("rounded-xl p-3 text-center", VERDICT_STYLE[kind].bg)}>
                  <p className={cn("font-serif text-2xl font-bold", VERDICT_STYLE[kind].text)}>{n}</p>
                  <p className={cn("text-[11px] font-semibold leading-tight", VERDICT_STYLE[kind].text)}>{VERDICT_META[kind].label}</p>
                </div>
              ))}
            </div>
          </div>
        </div>
      </motion.div>

      {data.unresolved.length > 0 && (
        <motion.div
          variants={item}
          role="alert"
          className="flex gap-3 rounded-xl border border-[#FCD34D] bg-[#FEF3C7] p-4 text-sm"
        >
          <TriangleAlert className="mt-0.5 shrink-0 text-[#B45309]" size={18} />
          <div>
            <p className="font-semibold text-[#B45309]">
              {data.unresolved.length} citation{data.unresolved.length === 1 ? "" : "s"} could not be checked
            </p>
            <p className="mt-1">
              The lookup failed after retries, so these have no verdict and are not counted in the score. Vet the
              brief again to retry:
            </p>
            <ul className="mt-1 list-disc pl-5">
              {data.unresolved.map((name, i) => (
                <li key={`${name}-${i}`}>{name}</li>
              ))}
            </ul>
          </div>
        </motion.div>
      )}

      {checked > 0 && (
        <>
          <motion.p variants={item} className="text-sm text-stone-500">
            Most serious findings are listed first.
          </motion.p>
          <div className="space-y-4">
            {data.verdicts.map((v, i) => (
              <motion.div key={`${v.citation}-${i}`} variants={item}>
                <VerdictCard v={v} />
              </motion.div>
            ))}
          </div>
        </>
      )}
    </motion.section>
  );
}
