import { Exhibits } from "@/components/Exhibits";
import { Hero } from "@/components/Hero";
import { Reveal } from "@/components/Motion";
import { ResearchGrid } from "@/components/ResearchGrid";
import { Showcase } from "@/components/Showcase";
import { VetWorkspace } from "@/components/VetWorkspace";

export default function Home() {
  return (
    <>
      <Hero />
      <div className="mx-auto max-w-5xl space-y-24 px-4 pb-8 pt-24 sm:px-6">
        <section aria-label="See CiteSafe in action">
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

        <section id="vet" className="scroll-mt-24 border-t border-stone-200 pt-16">
          <Reveal>
            <h2 className="mb-3 text-3xl text-ink sm:text-4xl">Vet Citations</h2>
            <p className="mb-8 max-w-xl text-stone-600">
              Upload or paste your draft. Every citation is checked against IndianKanoon, not a model&apos;s memory.
            </p>
          </Reveal>
          <VetWorkspace compact />
        </section>
      </div>
    </>
  );
}
