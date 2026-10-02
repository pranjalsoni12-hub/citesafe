"use client";

import Script from "next/script";
import { useCallback, useEffect, useRef, useState } from "react";
import { ApiError } from "@/lib/api";
import { useAuth } from "@/lib/auth";

interface GoogleId {
  initialize(config: { client_id: string; callback: (r: { credential: string }) => void }): void;
  renderButton(el: HTMLElement, options: Record<string, unknown>): void;
}
declare global {
  interface Window {
    google?: { accounts: { id: GoogleId } };
  }
}

const CLIENT_ID = (process.env.NEXT_PUBLIC_GOOGLE_CLIENT_ID ?? "").trim();

/** Google's own "Sign in with Google" button (Google Identity Services). The ID token it returns is sent to our
 *  API, which verifies it with Google before issuing a session: the browser is never trusted on its own. */
export function GoogleSignInButton({ size = "large", width }: { size?: "large" | "medium"; width?: number }) {
  const { signIn } = useAuth();
  const holder = useRef<HTMLDivElement>(null);
  const [error, setError] = useState<string | null>(null);

  const render = useCallback(() => {
    const id = window.google?.accounts.id;
    if (!id || !holder.current || !CLIENT_ID) return;
    id.initialize({
      client_id: CLIENT_ID,
      callback: ({ credential }) => {
        setError(null);
        signIn(credential).catch((e) =>
          setError(e instanceof ApiError ? e.message : "Sign-in failed. Please try again."),
        );
      },
    });
    holder.current.innerHTML = "";
    id.renderButton(holder.current, {
      type: "standard",
      theme: "outline",
      size,
      text: "signin_with",
      shape: "pill",
      logo_alignment: "left",
      ...(width ? { width } : {}),
    });
  }, [signIn, size, width]);

  // Render now if Google's script is already loaded (another instance loaded it); <Script onLoad> covers the rest.
  useEffect(() => {
    render();
  }, [render]);

  if (!CLIENT_ID) {
    if (size === "medium") return null; // keep the navbar clean; the sign-in card explains what is missing
    return (
      <p className="rounded-xl border border-stone-300 bg-stone-100 px-4 py-2 text-sm text-stone-600">
        Google sign-in is not configured yet (set NEXT_PUBLIC_GOOGLE_CLIENT_ID).
      </p>
    );
  }
  return (
    <div>
      <Script src="https://accounts.google.com/gsi/client" strategy="afterInteractive" onLoad={render} />
      <div ref={holder} className="min-h-10" aria-label="Sign in with Google" />
      {error && (
        <p role="alert" className="mt-2 text-sm text-[#B91C1C]">
          {error}
        </p>
      )}
    </div>
  );
}
