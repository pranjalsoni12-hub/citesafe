"use client";

import Link from "next/link";
import { motion } from "framer-motion";

const fade = (delay: number) => ({
  initial: { opacity: 0, y: 12 },
  animate: { opacity: 1, y: 0 },
  transition: { duration: 0.5, delay, ease: "easeOut" as const },
});

export function Hero() {
  return (
    <section className="mx-auto max-w-6xl px-4 pb-24 pt-20 sm:px-6 sm:pt-28">
      <motion.h1 {...fade(0)} className="mb-8 uppercase text-[#0F0E0D]">
        <span className="block text-2xl font-bold leading-[1.15] tracking-tight sm:text-3xl md:text-4xl lg:whitespace-nowrap lg:text-[2.75rem]">
          Built by a Litigator
        </span>
        <span className="block text-2xl font-bold leading-[1.15] tracking-tight sm:text-3xl md:text-4xl lg:whitespace-nowrap lg:text-[2.75rem]">
          To Eliminate AI-Hallucinated Citations
        </span>
      </motion.h1>
      <motion.p {...fade(0.1)} className="mb-10 max-w-3xl text-lg text-stone-700 md:text-xl">
        ChatGPT invents fake case law with total confidence. Verify every judgment and citation against original
        court records before you sign your brief.
      </motion.p>
      <motion.div {...fade(0.2)}>
        <Link
          href="/verify"
          className="inline-block rounded-full bg-[#111] px-8 py-4 text-sm font-medium text-white transition-transform hover:-translate-y-0.5"
        >
          Verify Citations
        </Link>
      </motion.div>
    </section>
  );
}
