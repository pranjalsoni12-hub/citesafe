import { FAILURES, VERDICT_STYLE } from "@/lib/content";
import { cn } from "@/lib/cn";

/** Two conceptual cards: the two ways a citation fails. */
export function Exhibits() {
  return (
    <div className="grid gap-6 md:grid-cols-2">
      {FAILURES.map((f) => (
        <article
          key={f.title}
          className={cn("rounded-xl border border-stone-200 border-l-4 bg-white p-7", VERDICT_STYLE[f.verdict].bar)}
        >
          <span
            className={cn(
              "inline-block rounded-full border px-3 py-0.5 text-xs font-semibold",
              VERDICT_STYLE[f.verdict].badge,
            )}
          >
            {f.tag}
          </span>
          <h3 className="mt-4 text-2xl text-ink">
            {f.n}. {f.title}
          </h3>
          <p className="mt-3 leading-relaxed text-stone-600">{f.text}</p>
        </article>
      ))}
    </div>
  );
}
