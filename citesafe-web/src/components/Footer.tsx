import Link from "next/link";
import { ENTITY } from "@/lib/content";
import { BuildStamp } from "./BuildStamp";

export function Footer() {
  return (
    <footer className="mt-16 border-t border-stone-200">
      <div className="mx-auto max-w-6xl px-4 py-8 text-sm text-stone-500 sm:px-6">
        <p className="font-serif text-lg text-stone-900">CiteSafe</p>
        <nav aria-label="Footer" className="mt-3 flex flex-wrap gap-x-5 gap-y-2 text-stone-700">
          <Link href="/">Home</Link>
          <Link href="/about">About</Link>
          <Link href="/pricing">Pricing</Link>
          <Link href="/terms">Terms</Link>
          <Link href="/privacy">Privacy</Link>
          <Link href="/refund">Refund</Link>
          <Link href="/contact">Contact</Link>
        </nav>
        <p className="mt-3">{ENTITY.name}, {ENTITY.location}</p>
        <p className="mt-3">
          Legal citation integrity for Indian law. Ground truth comes from judicial records, never from a model&apos;s
          memory. CiteSafe is a verification aid, not legal advice: read the judgment before you cite it.
        </p>
        <p className="mt-4 text-xs text-stone-400">
          Ground truth cross-referenced with public judicial records via IndianKanoon. CiteSafe operates independently.
        </p>
        <BuildStamp />
      </div>
    </footer>
  );
}
