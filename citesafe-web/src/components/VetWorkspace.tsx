"use client";

import { useAuth } from "@/lib/auth";
import { VetConsole } from "./VetConsole";
import { VetGate } from "./VetGate";

/** The sign-in gate: guests get the product tour, signed-in users get the working console. */
export function VetWorkspace({ compact = false }: { compact?: boolean }) {
  const { status } = useAuth();
  if (status === "loading") {
    return <div className="h-64 animate-pulse rounded-2xl bg-stone-200/60" aria-label="Loading" />;
  }
  return status === "authed" ? <VetConsole /> : <VetGate compact={compact} />;
}
