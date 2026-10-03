import type { Metadata } from "next";
import { Reveal } from "@/components/Motion";

export const metadata: Metadata = { title: "About | CiteSafe" };

export default function AboutPage() {
  return (
    <article className="mx-auto max-w-4xl px-4 py-16 sm:px-6">
      <Reveal>
        <p className="text-xs font-semibold tracking-[0.2em] text-stone-500">FROM THE CHAMBERS</p>
        <blockquote className="mt-6 font-serif text-4xl leading-tight text-stone-900 sm:text-6xl">
          “Built by a Litigator, for Litigators.”
        </blockquote>
      </Reveal>

      <hr className="my-14 border-stone-300" />

      <div className="grid gap-12 md:grid-cols-2 md:gap-16">
        <Reveal>
          <h2 className="text-sm font-semibold uppercase tracking-[0.18em] text-stone-500">The Practice</h2>
          <p className="mt-4 text-lg leading-relaxed text-stone-800">
            Seven-plus years of commercial litigation before the Delhi High Court and the Supreme Court of India.
          </p>
          <p className="mt-4 leading-relaxed text-stone-600">
            CiteSafe exists because a citation that looks right is not the same as one that is right, and the
            difference is usually discovered in open court.
          </p>
        </Reveal>

        <Reveal delay={0.1}>
          <h2 className="text-sm font-semibold uppercase tracking-[0.18em] text-stone-500">The Machine</h2>
          <p className="mt-4 text-lg leading-relaxed text-stone-800">
            Deterministic verification against judicial records, not generative guessing.
          </p>
          <p className="mt-4 leading-relaxed text-stone-600">
            A language model answers from memory, and memory is where fabricated and inverted citations come from.
            CiteSafe never asks a model whether a case exists. The ground truth is the public judicial record; an AI
            model only compares your claimed proposition with the text of the judgment actually retrieved.
          </p>

          <hr className="my-8 border-stone-200" />

          <h3 className="text-sm font-semibold uppercase tracking-[0.18em] text-stone-500">Confidentiality</h3>
          <p className="mt-4 leading-relaxed text-stone-600">
            Sign-in is required, so your briefs stay yours. Each verified brief is saved so you can reopen it, encrypted
            at rest with AES-256 and visible only to you; delete any brief whenever you like. CiteSafe does not train
            any model on your drafts and does not share them. To verify a citation, only its citation string and a
            short excerpt of the claimed proposition are sent to the AI model provider (Groq, or Google Gemini as a
            fallback) and to IndianKanoon / DuckDuckGo. For privileged matters, check that provider&apos;s data terms
            and use an API key with training on inputs disabled: free-tier terms may allow the provider to use inputs.
          </p>
          <p className="mt-4 leading-relaxed text-stone-600">
            To personalise your dashboard, CiteSafe also keeps a short memory with Mem0, a third-party service: the
            area of law, the courts and the precedents you checked, and which were flagged. Never your brief text or
            your claims. You can clear it any time from Past verified briefs.
          </p>
        </Reveal>
      </div>
    </article>
  );
}
