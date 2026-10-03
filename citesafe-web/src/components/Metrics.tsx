import { Reveal } from "@/components/Motion";
import { METRICS } from "@/lib/content";

/** Full-width dark band under the hero. */
export function Metrics() {
  return (
    <section aria-label="CiteSafe in numbers" className="bg-[#0D0D0E] text-white">
      <div className="mx-auto max-w-6xl px-4 py-20 sm:px-6 sm:py-28">
        <Reveal>
          <h2 className="max-w-3xl font-serif text-3xl leading-tight sm:text-4xl">
            Helping Counsel Eliminate AI Hallucinations and File with Measurable Confidence
          </h2>
        </Reveal>
        <dl className="mt-16 grid gap-x-8 gap-y-12 sm:grid-cols-2 lg:grid-cols-4">
          {METRICS.map((m, i) => (
            <Reveal key={m.label} delay={i * 0.08}>
              <dt className="font-serif text-6xl leading-none sm:text-7xl">{m.value}</dt>
              <dd className="mt-4 max-w-[16rem] text-sm text-stone-400">{m.label}</dd>
            </Reveal>
          ))}
        </dl>
      </div>
    </section>
  );
}
