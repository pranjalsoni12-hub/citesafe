"use client";

import { motion } from "framer-motion";
import { EYEBROW } from "@/lib/content";

const fade = (delay: number) => ({
  initial: { opacity: 0, y: 12 },
  animate: { opacity: 1, y: 0 },
  transition: { duration: 0.5, delay, ease: "easeOut" as const },
});

export function Hero() {
  return (
    <section className="mx-auto max-w-5xl px-4 pb-4 pt-16 sm:px-6 sm:pt-24">
      <motion.p
        {...fade(0)}
        className="mb-4 inline-flex items-center rounded-full border border-stone-300 bg-stone-100/90 px-3.5 py-1 text-xs font-semibold uppercase tracking-wider text-stone-900"
      >
        {EYEBROW}
      </motion.p>
      <motion.p {...fade(0.1)} className="mb-3 font-serif text-xl leading-snug text-stone-600 md:text-2xl">
        Your junior trusted ChatGPT. ChatGPT hallucinated with total confidence.
      </motion.p>
      <motion.h1
        {...fade(0.2)}
        className="mb-8 max-w-3xl font-serif text-3xl font-medium leading-tight text-[#0F0E0D] md:text-5xl"
      >
        Verify every precedent against original judgments before you sign your brief.
      </motion.h1>
      <motion.div {...fade(0.3)} className="mt-2">
        <a
          href="#vet"
          className="inline-block rounded-full bg-[#111] px-7 py-3.5 text-sm font-medium text-white transition-transform hover:-translate-y-0.5"
        >
          Vet Citations Now →
        </a>
      </motion.div>
    </section>
  );
}
