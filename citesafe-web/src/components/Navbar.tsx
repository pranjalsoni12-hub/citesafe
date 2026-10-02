"use client";

import Image from "next/image";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { ChevronDown, History, LogOut, Menu, X } from "lucide-react";
import { useAuth } from "@/lib/auth";
import { cn } from "@/lib/cn";
import { GoogleSignInButton } from "./GoogleSignInButton";

const LINKS = [
  { href: "/", label: "Home" },
  { href: "/vet", label: "Vet Citations" },
  { href: "/pricing", label: "Pricing" },
  { href: "/about", label: "About" },
  { href: "/contact", label: "Contact" },
];

const CTA = "rounded-full bg-[#111] px-5 py-2 text-sm font-medium text-white transition-colors hover:bg-black";

function UserMenu() {
  const { user, signOut } = useAuth();
  const pathname = usePathname();
  const router = useRouter();
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const close = (e: MouseEvent) => ref.current && !ref.current.contains(e.target as Node) && setOpen(false);
    document.addEventListener("mousedown", close);
    return () => document.removeEventListener("mousedown", close);
  }, []);

  if (!user) return null;
  const units = user.is_admin ? "Admin · unlimited" : `${user.units_left ?? 0} draft unit${user.units_left === 1 ? "" : "s"} left`;

  function openHistory() {
    setOpen(false);
    if (pathname === "/vet") window.dispatchEvent(new Event("citesafe:open-history"));
    else router.push("/vet?history=1");
  }

  return (
    <div className="relative" ref={ref}>
      <button
        type="button"
        onClick={() => setOpen((o) => !o)}
        aria-expanded={open}
        aria-haspopup="menu"
        className="flex items-center gap-2 rounded-full border border-stone-300 bg-white py-1 pl-1 pr-3 text-sm"
      >
        <span className="flex h-7 w-7 items-center justify-center rounded-full bg-[#111] text-xs font-semibold text-white">
          {(user.name ?? user.email)[0]?.toUpperCase()}
        </span>
        <span className="hidden max-w-32 truncate sm:inline">{user.name ?? user.email}</span>
        <ChevronDown size={14} aria-hidden />
      </button>
      {open && (
        <div role="menu" className="absolute right-0 z-50 mt-2 w-64 rounded-xl border border-stone-200 bg-white p-2 shadow-lg">
          <p className="truncate px-3 pt-2 text-sm font-medium">{user.email}</p>
          <p className="px-3 pb-2 text-xs text-stone-500">{units}</p>
          <button role="menuitem" type="button" onClick={openHistory} className="flex w-full items-center gap-2 rounded-lg px-3 py-2 text-sm hover:bg-stone-100">
            <History size={15} aria-hidden /> Past vetted briefs
          </button>
          <button
            role="menuitem"
            type="button"
            onClick={() => {
              setOpen(false);
              signOut();
            }}
            className="flex w-full items-center gap-2 rounded-lg px-3 py-2 text-sm hover:bg-stone-100"
          >
            <LogOut size={15} aria-hidden /> Sign out
          </button>
        </div>
      )}
    </div>
  );
}

export function Navbar() {
  const pathname = usePathname();
  const { status } = useAuth();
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
          <div className="ml-3 flex items-center gap-3">
            {status === "authed" ? (
              <UserMenu />
            ) : status === "guest" ? (
              <GoogleSignInButton size="medium" />
            ) : null}
            <Link href="/vet" className={CTA}>
              Vet Brief
            </Link>
          </div>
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
          <div className="px-3 py-2">{status === "authed" ? <UserMenu /> : status === "guest" ? <GoogleSignInButton size="medium" /> : null}</div>
          <Link href="/vet" onClick={() => setOpen(false)} className={cn(CTA, "mt-1 text-center")}>
            Vet Brief
          </Link>
        </nav>
      )}
    </header>
  );
}
