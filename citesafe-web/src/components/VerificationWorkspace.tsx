"use client";

import { VerificationConsole } from "./VerificationConsole";

/** Upload first: anyone can add a file; signing in is asked for only when they run the verification. */
export function VerificationWorkspace() {
  return <VerificationConsole />;
}
