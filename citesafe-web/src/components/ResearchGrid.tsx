"use client";

import { motion } from "framer-motion";
import { RESEARCH } from "@/lib/content";

export function ResearchGrid() {
  return (
    <div className="grid divide-y divide-stone-200 md:grid-cols-3 md:divide-x md:divide-y-0">
      {RESEARCH.map((r, i) => (
        <motion.div
          key={r.label}
          initial={{ opacity: 0, y: 14 }}
          whileInView={{ opacity: 1, y: 0 }}
          viewport={{ once: true, margin: "-40px" }}
          transition={{ duration: 0.4, delay: i * 0.1 }}
          className="py-8 md:px-8 md:py-2 md:first:pl-0 md:last:pr-0"
        >
          <p className="font-serif text-4xl text-ink md:text-5xl">{r.value}</p>
          <h3 className="mt-3 text-sm font-semibold uppercase tracking-wider text-stone-500">{r.label}</h3>
          <p className="mt-2 text-stone-700">{r.caption}</p>
          <details className="mt-3 text-sm text-stone-500">
            <summary className="cursor-pointer select-none text-xs font-medium underline underline-offset-2">Source</summary>
            <p className="mt-2">{r.detail}</p>
            <p className="mt-2 text-xs italic">{r.source}</p>
          </details>
        </motion.div>
      ))}
    </div>
  );
}
