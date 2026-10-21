"use client";

import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import { motion } from "framer-motion";
import { ArrowLeft, FileText, History, LoaderCircle, Upload, X } from "lucide-react";
import {
  ApiError,
  downloadReport,
  getRun,
  verifyCitation,
  verifyStream,
  checkApi,
} from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { UPLOAD_LIMITS } from "@/lib/content";
import { cn } from "@/lib/cn";
import type {
  Authorities,
  DocumentAnalysis,
  FortifierResult,
  HygieneFinding,
  RecheckValues,
  Run,
  RunMode,
  SourceTarget,
  UnresolvedCitation,
  Verdict,
  VerifyEvent,
} from "@/lib/types";
import { held, loadCache, SIGNED_OUT_EVENT, loadPointer, saveCache, savePointer, type VerifyView } from "@/lib/session";
import { ReportsTable } from "./ReportsTable";
import { SignInModal } from "./SignInModal";
import { QuotaModal, type QuotaInfo } from "./QuotaModal";
import { SourceNavContext, SourcePanel } from "./SourcePanel";
import { VerificationResults } from "./VerificationResults";

const ALLOWED = [".pdf", ".docx", ".txt"];

interface Hitl {
  message: string;
  total: number;
  analysis: DocumentAnalysis;
}
const MAX_BYTES = 10 * 1024 * 1024;
const ACTIVE_RUN_KEY = "citesafe.activeRun";
const POLL_MS = 2500;

interface Progress {
  current: number;
  total: number;
  name: string;
}

function storedRunId(): string | null {
  try {
    return window.localStorage.getItem(ACTIVE_RUN_KEY);
  } catch {
    return null;
  }
}

function rememberRun(id: string | null) {
  try {
    if (id) window.localStorage.setItem(ACTIVE_RUN_KEY, id);
    else window.localStorage.removeItem(ACTIVE_RUN_KEY);
  } catch {
    /* storage unavailable: results just won't survive a refresh */
  }
}

/** "Evaluating Maneka Gandhi v. Union of India..." -> "Maneka Gandhi v. Union of India". */
function nameFrom(message: string, fallback: string): string {
  const m = message.match(/^Evaluating (.*?)\.*$/);
  return m && m[1] ? m[1] : fallback;
}

const upsert = <T extends { id: string }>(list: T[], item: T): T[] => [...list.filter((x) => x.id !== item.id), item];

/** The signed-in workspace: input, live progress, results, history, recheck and PDF export. */
export function VerificationConsole() {
  const { token, status, user, refreshUser, sessionExpired: dropSession } = useAuth();
  const [text, setText] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [dragging, setDragging] = useState(false);
  const [streaming, setStreaming] = useState(false);
  const [polling, setPolling] = useState(false);
  const [finished, setFinished] = useState(false);
  const [progress, setProgress] = useState<Progress | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [verdicts, setVerdicts] = useState<Verdict[]>([]);
  const [unresolved, setUnresolved] = useState<UnresolvedCitation[]>([]);
  const [runId, setRunId] = useState<string | null>(null);
  const [authorities, setAuthorities] = useState<Authorities | null>(null);
  const [hygiene, setHygiene] = useState<HygieneFinding[]>([]);
  const [fortifier, setFortifier] = useState<FortifierResult | null>(null);
  const [sourceOpen, setSourceOpen] = useState(false);
  const [sourceTarget, setSourceTarget] = useState<SourceTarget | null>(null);
  const [runMode, setRunMode] = useState<RunMode>("full");
  const [hitl, setHitl] = useState<Hitl | null>(null);
  const [briefFile, setBriefFile] = useState<File | null>(null);
  const briefInputRef = useRef<HTMLInputElement>(null);
  const [quota, setQuota] = useState<QuotaInfo | null>(null);
  const [exporting, setExporting] = useState(false);
  const [historyOpen, setHistoryOpen] = useState(false);
  const [signInOpen, setSignInOpen] = useState(false);
  const [apiProblem, setApiProblem] = useState<string | null>(null);
  const pendingRun = useRef(false);
  const [view, setView] = useState<VerifyView>("start");
  const [hydrated, setHydrated] = useState(false);
  const [restoring, setRestoring] = useState(false);
  const cachedEmail = useRef<string | null>(null);

  const inputRef = useRef<HTMLInputElement>(null);
  const abortRef = useRef<AbortController | null>(null);
  const pollRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const runIdRef = useRef<string | null>(null);
  const mounted = useRef(true);
  const tok = token ?? "";

  // A dead session reopens the sign-in dialog; the file and text stay in place.
  const sessionExpired = useCallback(() => {
    dropSession();
    setSignInOpen(true);
  }, [dropSession]);

  useEffect(() => {
    void checkApi().then(setApiProblem);
  }, []);

  // Restore before the first paint: the right view appears at once, never an empty form that later jumps to a report.
  useLayoutEffect(() => {
    /* eslint-disable react-hooks/set-state-in-effect -- reading browser storage is only possible after mount */
    const p = loadPointer();
    setText(p.draft);
    if (held.file) setFile(held.file);
    if (held.brief) setBriefFile(held.brief);
    if (p.view === "report" && p.runId) {
      const cache = loadCache();
      runIdRef.current = p.runId;
      setRunId(p.runId);
      setView("report");
      if (cache && cache.runId === p.runId) {
        cachedEmail.current = cache.email;
        setVerdicts(cache.verdicts);
        setUnresolved(cache.unresolved);
        setAuthorities(cache.authorities);
        setRunMode(cache.mode);
        setFinished(true);
      } else {
        setRestoring(true); // nothing local to show yet: a neutral placeholder until the server copy arrives
      }
    } else if (p.runId) {
      runIdRef.current = p.runId;
      setRunId(p.runId);
    }
    setHydrated(true);
    /* eslint-enable react-hooks/set-state-in-effect */
  }, []);

  // Remember where the user is (pointer + draft only; report contents never go to localStorage).
  useEffect(() => {
    if (hydrated) savePointer({ runId, view, draft: text });
  }, [hydrated, runId, view, text]);

  useEffect(() => {
    if (hydrated && finished && runId && user) {
      saveCache({ email: user.email, runId, mode: runMode, verdicts, unresolved, authorities });
    }
  }, [hydrated, finished, runId, user, runMode, verdicts, unresolved, authorities]);

  // A different person signed in on this tab: drop the previous person's cached report.
  useEffect(() => {
    if (user && cachedEmail.current && cachedEmail.current !== user.email) {
      cachedEmail.current = null;
      saveCache(null);
      setVerdicts([]);
      setUnresolved([]);
      setAuthorities(null);
      setHygiene([]);
      setFortifier(null);
      setFinished(false);
      setRunId(null);
      runIdRef.current = null;
      setRestoring(false);
      setView("start");
    }
  }, [user]);

  // Explicit sign-out: the next person at this browser starts from a blank page.
  useEffect(() => {
    const reset = () => {
      abortRef.current?.abort();
      if (pollRef.current) clearTimeout(pollRef.current);
      setStreaming(false);
      setPolling(false);
      setText("");
      setFile(null);
      setBriefFile(null);
      setHitl(null);
      setNotice(null);
      setError(null);
      setVerdicts([]);
      setUnresolved([]);
      setAuthorities(null);
      setHygiene([]);
      setFortifier(null);
      setFinished(false);
      setProgress(null);
      setRunId(null);
      runIdRef.current = null;
      setRestoring(false);
      setView("start");
    };
    window.addEventListener(SIGNED_OUT_EVENT, reset);
    return () => window.removeEventListener(SIGNED_OUT_EVENT, reset);
  }, []);

  // Not signed in (or the session ended): there is no server copy to restore, so show the start screen.
  useEffect(() => {
    if (status === "guest" && view === "report") {
      // eslint-disable-next-line react-hooks/set-state-in-effect -- a report cannot be restored without a session
      setRestoring(false);
      setView("start");
    }
  }, [status, view]);

  const busy = streaming || polling;

  const fail = useCallback(
    (e: unknown, fallback: string) => {
      if (e instanceof ApiError && e.status === 401) return sessionExpired();
      setError(e instanceof ApiError ? e.message : fallback);
    },
    [sessionExpired],
  );

  const applyRun = useCallback((run: Run) => {
    runIdRef.current = run.run_id;
    setRunId(run.run_id);
    setVerdicts(run.verdicts ?? []);
    setUnresolved(run.unresolved ?? []);
    setAuthorities(run.authorities ?? null);
    setHygiene(run.hygiene ?? []);
    setFortifier(run.fortifier ?? null);
    setRunMode(run.mode ?? "full");
    setFinished(run.status !== "running");
    const done = (run.verdicts?.length ?? 0) + (run.unresolved?.length ?? 0);
    setProgress(run.status === "running" ? { current: Math.min(done + 1, run.citations_total), total: run.citations_total, name: "" } : null);
    if (run.status === "interrupted" || run.status === "failed") {
      setNotice("This brief was interrupted before it finished. Your draft was returned: verify it again.");
    }
  }, []);

  const stopPolling = useCallback(() => {
    if (pollRef.current) clearTimeout(pollRef.current);
    pollRef.current = null;
    setPolling(false);
  }, []);

  /** Follow a run that is still working on the server (after a refresh or a dropped connection). */
  const follow = useCallback(
    (id: string) => {
      setPolling(true);
      const tick = async () => {
        try {
          const run = await getRun(tok, id);
          if (!mounted.current) return;
          applyRun(run);
          if (run.status === "running") {
            pollRef.current = setTimeout(tick, POLL_MS);
          } else {
            setPolling(false);
            void refreshUser();
          }
        } catch (e) {
          if (!mounted.current) return;
          setPolling(false);
          if (e instanceof ApiError && e.status === 404) rememberRun(null);
          else fail(e, "Could not reach the API to resume your brief.");
        }
      };
      void tick();
    },
    [tok, applyRun, refreshUser, fail],
  );

  const openRun = useCallback(
    async (id: string) => {
      stopPolling();
      abortRef.current?.abort();
      setError(null);
      setNotice(null);
      try {
        const run = await getRun(tok, id);
        rememberRun(id);
        applyRun(run);
        setView("report");
        if (run.status === "running") follow(id);
      } catch (e) {
        if (e instanceof ApiError && e.status === 404) rememberRun(null);
        fail(e, "Could not open that report.");
      }
    },
    [tok, stopPolling, applyRun, follow, fail],
  );

  // Restore on load / when coming back from another page: results never vanish.
  useEffect(() => {
    mounted.current = true;
    if (!tok || pendingRun.current) return; // a run waiting for sign-in must not be overwritten by an old one
    let cancelled = false;
    (async () => {
      try {
        const id = runIdRef.current ?? storedRunId();
        if (id && !cancelled) {
          try {
            const run = await getRun(tok, id);
            if (cancelled) return;
            rememberRun(id);
            applyRun(run);
            if (run.status === "running") follow(id);
          } catch (e) {
            if (e instanceof ApiError && e.status === 404) {
              rememberRun(null);
              runIdRef.current = null;
              setRunId(null);
              setView("start");
            } else throw e;
          }
        }
        if (!cancelled) setRestoring(false);
      } catch (e) {
        if (!cancelled) fail(e, "Could not load your saved briefs.");
      }
    })();
    return () => {
      cancelled = true;
      mounted.current = false;
      abortRef.current?.abort();
      if (pollRef.current) clearTimeout(pollRef.current);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [tok]);

  useEffect(() => {
    const open = () => setHistoryOpen(true);
    window.addEventListener("citesafe:open-history", open);
    if (new URLSearchParams(window.location.search).get("history") === "1") open();
    return () => window.removeEventListener("citesafe:open-history", open);
  }, []);

  /** Signed in: run now. Not signed in: ask for it, and run as soon as it succeeds. */
  function requestRun() {
    if (token) return void run();
    pendingRun.current = true;
    setSignInOpen(true);
  }

  useEffect(() => {
    if (token && pendingRun.current) {
      pendingRun.current = false;
      setSignInOpen(false);
      void run();
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [token]);

  function closeSignIn() {
    pendingRun.current = false;
    setSignInOpen(false);
  }

  function pick(f: File | undefined | null) {
    if (!f) return;
    const ext = f.name.slice(f.name.lastIndexOf(".")).toLowerCase();
    if (!ALLOWED.includes(ext)) return setError("Unsupported file type. Upload a PDF, DOCX or TXT file.");
    if (f.size > MAX_BYTES) return setError("File is larger than 10 MB.");
    setError(null);
    held.file = f;
    setFile(f);
  }

  async function run(opts: { brief?: File | null; mode?: RunMode } = {}) {
    stopPolling();
    abortRef.current?.abort();
    const controller = new AbortController();
    abortRef.current = controller;
    setStreaming(true);
    setFinished(false);
    setError(null);
    setNotice(null);
    setVerdicts([]);
    setUnresolved([]);
    setAuthorities(null);
    setHygiene([]);
    setFortifier(null);
    setHitl(null);
    setRunMode(opts.mode ?? "full");
    setRunId(null);
    runIdRef.current = null;
    setProgress({ current: 0, total: 0, name: "" });
    let completed = false;
    let stopped = false;

    const onEvent = (e: VerifyEvent) => {
      switch (e.type) {
        case "needs_brief_context":
          stopped = true;
          setHitl({ message: e.message, total: e.total, analysis: e.document_analysis });
          break;
        case "run_started":
          setRunMode(e.mode ?? "full");
          runIdRef.current = e.run_id;
          setRunId(e.run_id);
          setView("report");
          rememberRun(e.run_id);
          void refreshUser();
          break;
        case "authorities":
          setAuthorities(e.data);
          break;
        case "progress":
          setProgress({ current: e.current, total: e.total, name: nameFrom(e.message, e.citation) });
          break;
        case "citation_resolved":
          setVerdicts((v) => upsert(v, e.data));
          break;
        case "case_assist":   // the card's resolution (cards, or the uniform notice) arrives after the verdict
          setVerdicts((list) =>
            list.map((v) =>
              v.id === e.id ? { ...v, case_assist: e.cards, case_assist_status: e.status, case_assist_notice: e.notice ?? null } : v,
            ),
          );
          break;
        case "authority_audit":   // later treatment of one card arrives after its verdict
          setVerdicts((list) =>
            list.map((v) => {
              if (v.id !== e.id) return v;
              if (e.proposition == null) return { ...v, authority_audit: e.block, authority_audit_status: e.status };
              const propositions = (v.propositions ?? []).map((p, i) =>
                i === e.proposition ? { ...p, authority_audit: e.block, authority_audit_status: e.status } : p,
              );
              return { ...v, propositions };
            }),
          );
          break;
        case "fortifier": {
          const { type: _ft, ...result } = e;
          void _ft;
          setFortifier(result);
          break;
        }
        case "citation_unresolved": {
          const { type: _t, ...u } = e;
          void _t;
          setUnresolved((list) => upsert(list, u));
          break;
        }
        case "completed":
          completed = true;
          setHygiene(e.hygiene ?? []);
          setFinished(true);
          void refreshUser();
          break;
        case "quota_exceeded":
          stopped = true;
          setQuota({ needed: e.needed, available: e.available, citations: e.citations });
          break;
        case "error":
          stopped = true;
          setError(e.message);
          break;
      }
    };

    try {
      await verifyStream({ text, file, brief: opts.brief ?? null, mode: opts.mode }, tok, onEvent, controller.signal);
      if (!completed && !stopped && runIdRef.current) {
        setNotice("The connection ended early. Picking up your saved progress…");
        follow(runIdRef.current);
      }
    } catch (e) {
      if (e instanceof DOMException && e.name === "AbortError") return;
      if (runIdRef.current && !(e instanceof ApiError && e.status === 401)) {
        // The server keeps verifying even when the connection drops: resume from the saved run.
        setNotice("The connection dropped, but your brief is still being verified. Resuming…");
        follow(runIdRef.current);
      } else {
        fail(e, "Something went wrong. Please try again.");
      }
    } finally {
      if (abortRef.current === controller) setStreaming(false);
    }
  }

  function cancel() {
    abortRef.current?.abort();
    setStreaming(false);
    if (runIdRef.current) setNotice("Stopped watching. Your brief keeps verifying in the background; reopen it from Past briefs.");
  }

  /** Re-verify one citation a human has checked. null = success, string = message for the panel. */
  async function recheck(citationId: string, values: RecheckValues, wasUnresolved: boolean, strictOriginal = false): Promise<string | null> {
    try {
      const res = await verifyCitation(tok, values, runId ? { runId, citationId } : undefined, strictOriginal);
      if (strictOriginal) void refreshUser();   // Keep Original uses a draft
      if (res.status === "unresolved") {
        return strictOriginal
          ? "The original citation could not be confirmed right now (the court-records lookup failed), so nothing was decided and no unit was used. Try again in a moment."
          : "Still could not be checked. Look for a typo in the name or citation and try again.";
      }
      const before = verdicts.find((v) => v.id === citationId)?.verdict;
      setVerdicts((list) => upsert(list, res.data));
      if (wasUnresolved) setUnresolved((list) => list.filter((u) => u.id !== citationId));
      if (res.data.verdict === before && before === "FABRICATED_PRECEDENT") {
        return "Re-checked against IndianKanoon: still no matching judgment. Look for a typo in the case name or citation.";
      }
      if (res.data.verdict === before && before === "MISQUOTED_JUDGMENT") {
        return "Re-checked: the judgment still does not support this claim. If the claim misstates your brief, edit it and verify again.";
      }
      return null;
    } catch (e) {
      if (e instanceof ApiError && e.status === 401) {
        sessionExpired();
        return "Your session expired. Please sign in again.";
      }
      return e instanceof ApiError ? e.message : "Something went wrong. Please try again.";
    }
  }

  async function exportPdf() {
    if (!runId) return;
    setExporting(true);
    try {
      await downloadReport(tok, runId);
    } catch (e) {
      if (e instanceof ApiError && e.status === 409) {
        // The server still holds a card awaiting a decision: show the server's truth (the card to act on), not a stale screen.
        try {
          applyRun(await getRun(tok, runId));
        } catch {
          /* the message below is still right */
        }
      }
      fail(e, "Could not create the PDF.");
    } finally {
      setExporting(false);
    }
  }

  const canRun = !busy && (file !== null || text.trim().length > 0);

  function pickBrief(f: File | undefined | null) {
    if (!f) return;
    const ext = f.name.slice(f.name.lastIndexOf(".")).toLowerCase();
    if (!ALLOWED.includes(ext)) return setError("Unsupported file type. Upload a PDF, DOCX or TXT file.");
    if (f.size > MAX_BYTES) return setError("File is larger than 10 MB.");
    setError(null);
    held.brief = f;
    setBriefFile(f);
  }
  const unitsText = user?.is_admin
    ? "Admin · unlimited"
    : user?.units_left != null
      ? `${user.units_left} draft${user.units_left === 1 ? "" : "s"} left`
      : "";
  const hasResults = verdicts.length > 0 || unresolved.length > 0;

  if (!hydrated) return <div className="h-64 animate-pulse rounded-2xl bg-stone-200/60" aria-label="Loading" />;

  return (
    <div id="console" className="scroll-mt-24">
      <div className="mb-5 flex flex-wrap items-center justify-between gap-3">
        {view === "report" ? (
          <button
            type="button"
            onClick={() => setView("start")}
            className="inline-flex items-center gap-1.5 text-sm font-medium text-stone-700 hover:text-ink"
          >
            <ArrowLeft size={15} aria-hidden /> Back to start
          </button>
        ) : (
          <p className="text-sm text-stone-600">
            {unitsText && <span className="rounded-full bg-stone-100 px-2.5 py-0.5 text-xs font-medium text-stone-700 ring-1 ring-stone-200">{unitsText}</span>}
          </p>
        )}
        <div className="flex items-center gap-4">
          {view === "start" && (hasResults || finished) && (
            <button type="button" onClick={() => setView("report")} className="text-sm font-medium text-stone-700 underline underline-offset-2">
              Back to current report
            </button>
          )}
          {token && (
            <button
              type="button"
              onClick={() => setHistoryOpen(true)}
              className="inline-flex items-center gap-1.5 text-sm text-stone-600 underline-offset-2 hover:text-ink hover:underline"
            >
              <History size={15} aria-hidden /> View Past Reports
            </button>
          )}
        </div>
      </div>
      {apiProblem && (
        <p role="alert" className="mb-4 rounded-xl border border-[#FCA5A5] bg-[#FEE2E2] p-3 text-sm text-[#B91C1C]">
          {apiProblem}
        </p>
      )}

      {view === "start" && (
        <>
      <div className="grid gap-4 md:grid-cols-2">
        <div
          onDragOver={(e) => {
            e.preventDefault();
            setDragging(true);
          }}
          onDragLeave={() => setDragging(false)}
          onDrop={(e) => {
            e.preventDefault();
            setDragging(false);
            pick(e.dataTransfer.files[0]);
          }}
          className={cn(
            "flex min-h-52 flex-col items-center justify-center rounded-2xl border border-dashed bg-stone-100/60 p-6 text-center transition-colors",
            dragging ? "border-stone-900 bg-stone-200/60" : "border-stone-300",
          )}
        >
          {file ? (
            <div className="flex items-center gap-2 rounded-full border border-stone-300 bg-white px-4 py-2 text-sm">
              <FileText size={16} />
              <span className="max-w-48 truncate">{file.name}</span>
              <button type="button" aria-label="Remove file" onClick={() => {
                  held.file = null;
                  setFile(null);
                }}>
                <X size={16} />
              </button>
            </div>
          ) : (
            <>
              <Upload className="text-stone-500" />
              <p className="mt-3 text-sm font-medium">
                Drag &amp; drop your brief or{" "}
                <button type="button" onClick={() => inputRef.current?.click()} className="underline underline-offset-2">
                  Choose file
                </button>
              </p>
              <p className="mt-1 text-xs text-stone-500">(PDF, DOCX up to {UPLOAD_LIMITS.mb} MB and {UPLOAD_LIMITS.pages} pages)</p>
            </>
          )}
          <input
            ref={inputRef}
            type="file"
            accept=".pdf,.docx,.txt"
            className="hidden"
            onChange={(e) => {
              pick(e.target.files?.[0]);
              e.target.value = "";
            }}
          />
        </div>

        <div>
          <label htmlFor="draft" className="sr-only">
            Paste your draft
          </label>
          <textarea
            id="draft"
            value={text}
            onChange={(e) => setText(e.target.value)}
            placeholder="Or paste the text of your brief, petition, or written submissions..."
            className="h-52 w-full resize-y rounded-2xl border border-stone-300 bg-white p-4 text-sm outline-none focus:border-stone-900"
          />
        </div>
      </div>

      <div className="mt-4 flex flex-wrap items-center gap-3">
        <button
          type="button"
          onClick={requestRun}
          disabled={!canRun}
          className="inline-flex items-center gap-2 rounded-full bg-[#111] px-6 py-3 text-sm font-medium text-white transition-transform hover:-translate-y-0.5 disabled:cursor-not-allowed disabled:opacity-50 disabled:hover:translate-y-0"
        >
          {busy && <LoaderCircle size={16} className="animate-spin" />}
          {busy ? "Verifying…" : "Run Verification →"}
        </button>
        {streaming && (
          <button type="button" onClick={cancel} className="text-sm text-stone-600 underline underline-offset-2">
            Stop watching
          </button>
        )}
      </div>

        </>
      )}

      {busy && !finished && progress && (
        <ProgressDashboard progress={progress} done={verdicts.length + unresolved.length} />
      )}

      {hitl && (
        <div role="region" aria-label="Brief needed" className="mt-6 rounded-2xl border border-[#FCD34D] bg-[#FFFBEB] p-6">
          <h2 className="text-xl text-ink">Standalone Judgment Compilation detected</h2>
          <p className="mt-2 text-sm text-stone-700">{hitl.message}</p>
          <p className="mt-2 text-xs text-stone-500">
            {hitl.total} authorities found
            {hitl.analysis.primary_subject_area ? ` · ${hitl.analysis.primary_subject_area}` : ""}. Nothing has been
            used or charged.
          </p>
          <div className="mt-4 flex flex-wrap items-center gap-3">
            {briefFile ? (
              <span className="inline-flex items-center gap-2 rounded-full border border-stone-300 bg-white px-4 py-2 text-sm">
                <FileText size={16} />
                <span className="max-w-48 truncate">{briefFile.name}</span>
                <button type="button" aria-label="Remove brief" onClick={() => {
                    held.brief = null;
                    setBriefFile(null);
                  }}>
                  <X size={16} />
                </button>
              </span>
            ) : (
              <button
                type="button"
                onClick={() => briefInputRef.current?.click()}
                className="rounded-full border border-stone-900 bg-white px-5 py-2 text-sm font-medium hover:bg-stone-100"
              >
                Upload Accompanying Brief / Petition (Recommended)
              </button>
            )}
            <input
              ref={briefInputRef}
              type="file"
              accept=".pdf,.docx,.txt"
              className="hidden"
              onChange={(e) => {
                pickBrief(e.target.files?.[0]);
                e.target.value = "";
              }}
            />
            {briefFile && (
              <button
                type="button"
                onClick={() => run({ brief: briefFile })}
                className="rounded-full bg-[#111] px-5 py-2 text-sm font-medium text-white"
              >
                Verify with this brief →
              </button>
            )}
            <button
              type="button"
              onClick={() => run({ mode: "existence_only" })}
              className="rounded-full border border-stone-300 bg-white px-5 py-2 text-sm hover:bg-stone-100"
            >
              Proceed with Citation Existence Checks Only
            </button>
            <button type="button" onClick={() => setHitl(null)} className="text-sm text-stone-500 underline">
              Cancel
            </button>
          </div>
        </div>
      )}

      {notice && (
        <p role="status" className="mt-4 rounded-xl border border-stone-300 bg-stone-100 p-3 text-sm text-stone-700">
          {notice}
        </p>
      )}
      {error && (
        <p role="alert" className="mt-4 rounded-xl border border-[#FCA5A5] bg-[#FEE2E2] p-3 text-sm text-[#B91C1C]">
          {error}
        </p>
      )}

      {view === "report" && restoring && !hasResults ? (
        <div className="mt-6 h-64 animate-pulse rounded-2xl bg-stone-200/60" aria-label="Loading report" />
      ) : null}

      {view === "report" && (hasResults || finished) ? (
        <SourceNavContext.Provider
          value={(t) => {
            setSourceTarget({ ...t, nonce: Date.now() });
            setSourceOpen(true);
          }}
        >
          {runId && tok && (
            <SourcePanel runId={runId} token={tok} open={sourceOpen} onToggle={() => setSourceOpen((o) => !o)} target={sourceTarget} />
          )}
          <VerificationResults
          verdicts={verdicts}
          unresolved={unresolved}
          finished={finished}
          onRecheck={(id, values) => recheck(id, values, false)}
          onRecheckUnresolved={(id, values) => recheck(id, values, true)}
          onKeepOriginal={(id, values) => recheck(id, values, false, true)}
          onExport={finished && runId ? exportPdf : undefined}
          exporting={exporting}
          authorities={authorities}
          hygiene={hygiene}
          fortifier={fortifier}
          mode={runMode}
        />
        </SourceNavContext.Provider>
      ) : null}

      {signInOpen && !token && <SignInModal onClose={closeSignIn} />}
      {quota && <QuotaModal info={quota} onClose={() => setQuota(null)} />}
      <ReportsTable
        open={historyOpen}
        token={tok}
        activeId={runId}
        onClose={() => setHistoryOpen(false)}
        onOpen={(id) => {
          setHistoryOpen(false);
          void openRun(id);
        }}
        onDeleted={(id) => {
          if (id === runIdRef.current) {
            rememberRun(null);
            runIdRef.current = null;
            setRunId(null);
            setVerdicts([]);
            setUnresolved([]);
            setAuthorities(null);
            setHygiene([]);
            setFortifier(null);
            setFinished(false);
            saveCache(null);
            setView("start");
          }
        }}
        onUnauthorized={sessionExpired}
      />
    </div>
  );
}

function ProgressDashboard({ progress, done }: { progress: Progress; done: number }) {
  const { current, total, name } = progress;
  const pct = total > 0 ? Math.min(100, Math.round((done / total) * 100)) : 0;
  return (
    <div className="mt-6" role="status" aria-live="polite">
      <div className="h-2 w-full overflow-hidden rounded-full bg-stone-200">
        <motion.div
          className={cn("h-full rounded-full bg-[#111]", total === 0 && "animate-pulse")}
          initial={false}
          animate={{ width: total === 0 ? "15%" : `${pct}%` }}
          transition={{ duration: 0.4, ease: "easeOut" }}
        />
      </div>
      <p className="mt-2 text-sm text-stone-600">
        {total === 0
          ? "Reading your brief and finding citations…"
          : `Verifying citation ${Math.max(1, current)} of ${total}${name ? `: ${name}` : ""} · ${pct}% complete`}
      </p>
    </div>
  );
}
