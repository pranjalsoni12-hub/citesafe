"use client";

import Image from "next/image";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useState } from "react";
import { Menu, X } from "lucide-react";
import { cn } from "@/lib/cn";

const LINKS = [
  { href: "/", label: "Home" },
  { href: "/vet", label: "Vet Citations" },
  { href: "/pricing", label: "Pricing" },
  { href: "/about", label: "About" },
  { href: "/contact", label: "Contact" },
];

const CTA = "rounded-full bg-[#111] px-5 py-2 text-sm font-medium text-white transition-colors hover:bg-black";

export function Navbar() {
  const pathname = usePathname();
  const [open, setOpen] = useState(false);

  return (
    <header className="sticky top-0 z-50 border-b border-stone-200/50 bg-stone-50/80 backdrop-blur-md">
      <div className="mx-auto flex max-w-6xl items-center justify-between gap-4 px-4 py-3 sm:px-6">
        <Link href="/" className="flex items-center gap-3" onClick={() => setOpen(false)}>
          {/* The logo artwork is the "CiteSafe" wordmark itself. */}
          <Image src="/logo.svg" alt="CiteSafe" width={740} height={205} priority className="h-11 w-auto" />
        </Link>

        <nav aria-label="Main" className="hidden items-center gap-1 md:flex">
          {LINKS.map((l) => (
            <Link
              key={l.href}
              href={l.href}
              aria-current={pathname === l.href ? "page" : undefined}
              className={cn(
                "rounded-full px-3 py-1.5 text-sm transition-colors hover:text-ink",
                pathname === l.href ? "font-semibold text-ink" : "text-stone-500",
              )}
            >
              {l.label}
            </Link>
          ))}
          <Link href="/vet" className={cn(CTA, "ml-3")}>
            Vet Brief
          </Link>
        </nav>

        <button
          type="button"
          className="rounded-md p-2 md:hidden"
          aria-label={open ? "Close menu" : "Open menu"}
          aria-expanded={open}
          onClick={() => setOpen((o) => !o)}
        >
          {open ? <X size={22} /> : <Menu size={22} />}
        </button>
      </div>

      {open && (
        <nav aria-label="Mobile" className="flex flex-col gap-1 border-t border-stone-200/50 px-4 py-3 md:hidden">
          {LINKS.map((l) => (
            <Link
              key={l.href}
              href={l.href}
              onClick={() => setOpen(false)}
              className={cn("rounded-md px-3 py-2 text-sm", pathname === l.href ? "font-semibold" : "text-stone-500")}
            >
              {l.label}
            </Link>
          ))}
          <Link href="/vet" onClick={() => setOpen(false)} className={cn(CTA, "mt-1 text-center")}>
            Vet Brief
          </Link>
        </nav>
      )}
    </header>
  );
}
