"use client";

import { useEffect, useId, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { GLOSSARY } from "@/lib/content";
import { cn } from "@/lib/cn";

const WIDTH = 264;
const GAP = 6;
const MARGIN = 8;

/**
 * ⓘ next to a taxonomy term. The popover is portalled to <body> with fixed coordinates measured from the trigger, so no card border,
 * overflow-hidden row or table can clip it; it flips above the trigger near the bottom edge and stays inside the viewport sideways.
 * Opens on hover and keyboard focus, toggles on tap, closes on Escape / scroll / resize / leaving.
 */
export function InfoTip({ term, text, className }: { term: string; text?: string; className?: string }) {
  const body = text ?? GLOSSARY[term];
  const id = useId();
  const btn = useRef<HTMLButtonElement>(null);
  const [pos, setPos] = useState<{ left: number; top: number; above: boolean } | null>(null);

  const open = () => {
    const r = btn.current?.getBoundingClientRect();
    if (!r) return;
    const left = Math.min(Math.max(MARGIN, r.left + r.width / 2 - WIDTH / 2), window.innerWidth - WIDTH - MARGIN);
    const above = r.bottom + GAP + 120 > window.innerHeight && r.top > 140;
    setPos({ left, top: above ? r.top - GAP : r.bottom + GAP, above });
  };
  const close = () => setPos(null);

  useEffect(() => {
    if (!pos) return;
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && close();
    window.addEventListener("keydown", onKey);
    window.addEventListener("scroll", close, true);
    window.addEventListener("resize", close);
    return () => {
      window.removeEventListener("keydown", onKey);
      window.removeEventListener("scroll", close, true);
      window.removeEventListener("resize", close);
    };
  }, [pos]);

  if (!body) return null;
  return (
    <>
      <button
        ref={btn}
        type="button"
        aria-label={`What does “${term}” mean?`}
        aria-describedby={pos ? id : undefined}
        aria-expanded={pos !== null}
        data-testid="info-tip"
        onMouseEnter={open}
        onMouseLeave={close}
        onFocus={open}
        onBlur={close}
        onClick={(e) => {
          e.stopPropagation();
          if (pos) close();
          else open();
        }}
        className={cn(
          "ml-1 inline-flex h-4 w-4 shrink-0 cursor-help items-center justify-center rounded-full align-middle text-[13px] leading-none opacity-70 hover:opacity-100 focus-visible:opacity-100 focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-stone-500",
          className,
        )}
      >
        <span aria-hidden>ⓘ</span>
      </button>
      {pos &&
        createPortal(
          <div
            id={id}
            role="tooltip"
            style={{ position: "fixed", left: pos.left, top: pos.top, width: WIDTH, transform: pos.above ? "translateY(-100%)" : undefined, zIndex: 1000 }}
            className="pointer-events-none rounded-lg border border-stone-200 bg-white p-3 text-xs font-normal normal-case leading-relaxed tracking-normal text-stone-700 shadow-lg"
          >
            <p className="mb-0.5 font-semibold text-stone-900">{term}</p>
            {body}
          </div>,
          document.body,
        )}
    </>
  );
}
