import type { Authorities, RunMode, UnresolvedCitation, Verdict } from "./types";

/**
 * What /verify remembers so a refresh, Back or Home-and-return loses nothing.
 *  - localStorage: only a pointer (which report is open, which view) and the pasted draft text. Report contents
 *    are never written there: they stay in the encrypted server history.
 *  - sessionStorage: a copy of the open report, tab-scoped and gone when the tab closes, only to paint it
 *    instantly while the server copy loads.
 *  - memory: the dropped File objects (they cannot be serialised), kept across client-side navigation.
 */
const POINTER_KEY = "citesafe.verify";
const CACHE_KEY = "citesafe.verify.cache";
const MAX_DRAFT = 200_000;
export const SIGNED_OUT_EVENT = "citesafe:signed-out";

export type VerifyView = "start" | "report";

export interface Pointer {
  runId: string | null;
  view: VerifyView;
  draft: string;
}

export interface CachedReport {
  email: string;
  runId: string;
  mode: RunMode;
  verdicts: Verdict[];
  unresolved: UnresolvedCitation[];
  authorities: Authorities | null;
}

function read<T>(store: "local" | "session", key: string): T | null {
  try {
    const raw = (store === "local" ? window.localStorage : window.sessionStorage).getItem(key);
    return raw ? (JSON.parse(raw) as T) : null;
  } catch {
    return null;
  }
}

function write(store: "local" | "session", key: string, value: unknown) {
  try {
    const s = store === "local" ? window.localStorage : window.sessionStorage;
    if (value === null) s.removeItem(key);
    else s.setItem(key, JSON.stringify(value));
  } catch {
    /* storage unavailable or full: the page still works, it just will not survive a refresh */
  }
}

export function loadPointer(): Pointer {
  const p = read<Partial<Pointer>>("local", POINTER_KEY);
  return {
    runId: typeof p?.runId === "string" ? p.runId : null,
    view: p?.view === "report" ? "report" : "start",
    draft: typeof p?.draft === "string" ? p.draft : "",
  };
}

export function savePointer(p: Pointer) {
  const empty = !p.runId && !p.draft;
  write("local", POINTER_KEY, empty ? null : { ...p, draft: p.draft.slice(0, MAX_DRAFT) });
}

export function loadCache(): CachedReport | null {
  return read<CachedReport>("session", CACHE_KEY);
}

export function saveCache(c: CachedReport | null) {
  write("session", CACHE_KEY, c);
}

/** Sign-out: nothing of the previous person's work stays in this browser. */
export function clearSession() {
  write("local", POINTER_KEY, null);
  write("session", CACHE_KEY, null);
  held.file = null;
  held.brief = null;
  window.dispatchEvent(new Event(SIGNED_OUT_EVENT)); // an open /verify page empties itself too
}

/** Files dropped on /verify, kept in memory while the user moves around the site. */
export const held: { file: File | null; brief: File | null } = { file: null, brief: null };
