"use client";

import Image from "next/image";
import { useCallback, useEffect, useState } from "react";
import { AnimatePresence, motion } from "framer-motion";
import { ChevronLeft, ChevronRight } from "lucide-react";
import { SHOWCASE } from "@/lib/content";
import { cn } from "@/lib/cn";

/** Interactive product tour: real screenshots of the real app on a dark grain stage (Harvey-style). */
export function Showcase({ cta }: { cta?: React.ReactNode }) {
  const [i, setI] = useState(0);
  const [paused, setPaused] = useState(false);
  const go = useCallback((n: number) => setI((n + SHOWCASE.length) % SHOWCASE.length), []);

  useEffect(() => {
    if (paused) return;
    const t = setTimeout(() => go(i + 1), 6500);
    return () => clearTimeout(t);
  }, [i, paused, go]);

  const slide = SHOWCASE[i];
  return (
    <section
      aria-roledescription="carousel"
      aria-label="Product tour"
      onMouseEnter={() => setPaused(true)}
      onMouseLeave={() => setPaused(false)}
    >
      <div className="grain relative overflow-hidden rounded-2xl p-4 sm:p-10">
        <div className="relative mx-auto aspect-[8/5] w-full max-w-5xl overflow-hidden rounded-xl bg-stone-100 shadow-2xl ring-1 ring-black/20">
          <AnimatePresence mode="wait">
            <motion.div
              key={slide.src}
              className="absolute inset-0"
              initial={{ opacity: 0, scale: 0.985 }}
              animate={{ opacity: 1, scale: 1 }}
              exit={{ opacity: 0 }}
              transition={{ duration: 0.35 }}
            >
              <Image
                src={slide.src}
                alt={`${slide.title}: screenshot of CiteSafe`}
                fill
                sizes="(min-width: 1024px) 960px, 100vw"
                className="object-cover object-top"
                priority={i === 0}
              />
            </motion.div>
          </AnimatePresence>
        </div>
        <button
          type="button"
          onClick={() => go(i - 1)}
          aria-label="Previous slide"
          className="absolute left-2 top-1/2 hidden -translate-y-1/2 rounded-full bg-white/90 p-2 shadow hover:bg-white sm:block"
        >
          <ChevronLeft size={20} />
        </button>
        <button
          type="button"
          onClick={() => go(i + 1)}
          aria-label="Next slide"
          className="absolute right-2 top-1/2 hidden -translate-y-1/2 rounded-full bg-white/90 p-2 shadow hover:bg-white sm:block"
        >
          <ChevronRight size={20} />
        </button>
      </div>

      <div className="mt-6 grid gap-6 md:grid-cols-[1fr_auto] md:items-end">
        <div aria-live="polite">
          <p className="text-xs font-semibold uppercase tracking-widest text-stone-500">
            {String(i + 1).padStart(2, "0")} / {String(SHOWCASE.length).padStart(2, "0")}
          </p>
          <h3 className="mt-2 text-2xl text-ink sm:text-3xl">{slide.title}</h3>
          <p className="mt-2 max-w-2xl text-stone-600">{slide.text}</p>
        </div>
        <div className="flex gap-2" role="tablist" aria-label="Choose slide">
          {SHOWCASE.map((s, n) => (
            <button
              key={s.src}
              type="button"
              role="tab"
              aria-selected={n === i}
              aria-label={`Slide ${n + 1}: ${s.title}`}
              onClick={() => go(n)}
              className={cn("h-2 rounded-full transition-all", n === i ? "w-8 bg-stone-900" : "w-2 bg-stone-300 hover:bg-stone-400")}
            />
          ))}
        </div>
      </div>
      {cta && <div className="mt-8">{cta}</div>}
    </section>
  );
}
