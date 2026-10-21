"use client";

import { VerificationConsole } from "./VerificationConsole";
import { NO_CAPTURE } from "./PostHogProvider";

/** Upload first: anyone can add a file; signing in is asked for only when they run the verification. */
export function VerificationWorkspace() {
  // Never recorded by session replay: this is where a client's brief, citations, verdicts and report appear.
  return (
    <div className={NO_CAPTURE}>
      <VerificationConsole />
    </div>
  );
}
