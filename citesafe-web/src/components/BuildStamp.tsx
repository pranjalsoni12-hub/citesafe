"use client";

import { useEffect, useState } from "react";
import { getHealth } from "@/lib/api";

const WEB = process.env.NEXT_PUBLIC_BUILD_SHA || "dev";

/** "web abc1234 · api def5678". Turns amber when the two differ: the frontend and the API were deployed from different commits. */
export function BuildStamp() {
  const [api, setApi] = useState<string | null>(null);
  useEffect(() => {
    let live = true;
    void getHealth().then((h) => live && setApi(h?.commit ?? null));
    return () => {
      live = false;
    };
  }, []);
  const skewed = !!api && WEB !== "dev" && api !== WEB;
  return (
    <p className={skewed ? "mt-1 text-[11px] text-[#B45309]" : "mt-1 text-[11px] text-stone-400"}>
      web {WEB} · api {api ?? "?"}
      {skewed ? " — different builds: redeploy the older side, then hard refresh." : ""}
    </p>
  );
}
