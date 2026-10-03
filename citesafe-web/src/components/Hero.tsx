"use client";

import { motion } from "framer-motion";
import { VetWorkspace } from "@/components/VetWorkspace";

const fade = (delay: number) => ({
  initial: { opacity: 0, y: 12 },
  animate: { opacity: 1, y: 0 },
  transition: { duration: 0.5, delay, ease: "easeOut" as const },
});

export function Hero() {
  return (
    <section className="mx-auto max-w-5xl px-4 pb-16 pt-20 sm:px-6 sm:pt-28">
      <motion.h1
        {...fade(0)}
        className="mb-8 max-w-4xl font-serif text-4xl font-bold uppercase leading-[1.1] tracking-tight text-[#0F0E0D] md:text-6xl"
      >
        Built by a Litigator to Eliminate AI-Hallucinated Citations
      </motion.h1>
      <motion.p {...fade(0.1)} className="mb-10 max-w-3xl text-lg text-stone-700 md:text-xl">
        ChatGPT invents fake case law with total confidence. Verify every judgment and citation against original
        court records before you sign your brief.
      </motion.p>
      <motion.div {...fade(0.2)}>
        <a
          href="#verify"
          className="inline-block rounded-full bg-[#111] px-8 py-4 text-sm font-medium text-white transition-transform hover:-translate-y-0.5"
        >
          Verify Citations
        </a>
        <p className="mt-4 text-sm text-stone-500">
          PDF &amp; DOCX • High Courts &amp; Supreme Court of India • 1 brief = maximum 8 citations
        </p>
      </motion.div>
      <motion.div {...fade(0.3)} id="verify" className="mt-14 scroll-mt-24">
        <VetWorkspace compact />
      </motion.div>
    </section>
  );
}
