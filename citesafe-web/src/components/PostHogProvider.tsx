"use client";

import { Suspense, useEffect, type ReactNode } from "react";
import { usePathname, useSearchParams } from "next/navigation";
import posthog from "posthog-js";
import { PostHogProvider as Provider } from "posthog-js/react";

const KEY = (process.env.NEXT_PUBLIC_POSTHOG_KEY ?? "").trim();
const HOST = (process.env.NEXT_PUBLIC_POSTHOG_HOST ?? "").trim() || "https://us.i.posthog.com";

/** Elements carrying this class are never recorded (the verification workspace: client briefs, citations, verdicts, reports). */
export const NO_CAPTURE = "ph-no-capture";

let started = false;

function start(): boolean {
  if (!KEY) return false;
  if (!started) {
    started = true;
    posthog.init(KEY, {
      api_host: HOST,
      debug: true, // the browser console shows whether ingestion succeeded, or what blocked it (an adblocker, a missing key)
      capture_pageview: false, // App Router navigations are client-side: PageView below reports each route change
      person_profiles: "identified_only", // visitors stay anonymous; nothing here ever calls identify()
      session_recording: { maskAllInputs: true, blockSelector: `.${NO_CAPTURE}` },
    });
  }
  return true;
}

function PageView() {
  const pathname = usePathname();
  const search = useSearchParams();
  useEffect(() => {
    if (!start() || !pathname) return;
    const query = search?.toString();
    posthog.capture("$pageview", { $current_url: window.location.origin + pathname + (query ? `?${query}` : "") });
  }, [pathname, search]);
  return null;
}

/** Pageviews and session replays. Without NEXT_PUBLIC_POSTHOG_KEY it renders its children and does nothing. */
export function PostHogProvider({ children }: { children: ReactNode }) {
  if (!KEY) return <>{children}</>;
  return (
    <Provider client={posthog}>
      <Suspense fallback={null}>
        <PageView />
      </Suspense>
      {children}
    </Provider>
  );
}
