import { Exhibits } from "@/components/Exhibits";
import { Hero } from "@/components/Hero";
import { Reveal } from "@/components/Motion";
import { ResearchGrid } from "@/components/ResearchGrid";
import { Showcase } from "@/components/Showcase";
import { PricingGrid } from "@/components/PricingGrid";
import { Metrics } from "@/components/Metrics";

export default function Home() {
  return (
    <>
      <Hero />
      <Metrics />
      <div className="mx-auto max-w-5xl space-y-24 px-4 pb-8 pt-24 sm:px-6">
        <section id="features" aria-label="See CiteSafe in action" className="scroll-mt-24">
          <Reveal>
            <h2 className="mb-10 text-3xl text-ink sm:text-4xl">See what you get</h2>
          </Reveal>
          <Showcase />
        </section>

        <section>
          <Reveal>
            <h2 className="mb-10 text-3xl text-ink sm:text-4xl">What the research says</h2>
          </Reveal>
          <ResearchGrid />
        </section>

        <section>
          <Reveal>
            <h2 className="mb-10 text-3xl text-ink sm:text-4xl">Two Ways a Citation Fails</h2>
          </Reveal>
          <Reveal>
            <Exhibits />
          </Reveal>
        </section>

        <section id="pricing" className="scroll-mt-24 border-t border-stone-200 pt-16">
          <Reveal>
            <h2 className="mb-2 text-3xl text-ink sm:text-4xl">Simple pricing</h2>
            <p className="mb-10 text-stone-600">Beta Access: payments are not live yet, so nothing is charged today.</p>
          </Reveal>
          <PricingGrid />
        </section>
      </div>
    </>
  );
}
