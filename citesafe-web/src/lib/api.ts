import type { Insights, RecheckResponse, RecheckValues, Run, RunSource, User, VerifyEvent } from "./types";

/** The first http(s) URL in the setting: survives a Markdown link like "[https://x](https://x)" pasted into env. */
export function cleanBaseUrl(raw: string | undefined, production = process.env.NODE_ENV === "production"): string {
  const m = (raw ?? "").match(/https?:\/\/[^\s\]\)\[]+/);
  // A production build must never silently fall back to localhost: an empty value means "not configured".
  return (m ? m[0] : production ? "" : "http://localhost:8000").replace(/\/+$/, "");
}

export const API_URL = cleanBaseUrl(process.env.NEXT_PUBLIC_API_URL);

export class ApiError extends Error {
  status?: number;
  data?: unknown;
  constructor(message: string, status?: number, data?: unknown) {
    super(message);
    this.status = status;
    this.data = data;
  }
}

const NOT_CONFIGURED =
  "This site is not connected to the CiteSafe server yet: NEXT_PUBLIC_API_URL is not set on this deployment.";

function host(): string {
  try {
    return new URL(API_URL).host;
  } catch {
    return API_URL;
  }
}

/** Thrown before any request when the deployment has no API address. */
function assertConfigured() {
  if (!API_URL) throw new ApiError(NOT_CONFIGURED);
}

/** A failed fetch (no HTTP answer at all): the server is down or starting up, or it is blocking this site (CORS). */
function unreachable(): ApiError {
  return new ApiError(
    `Could not reach the CiteSafe server (${host()}). It may be starting up, or it is not allowing this site. Try again in a moment.`,
  );
}

/** The API's build, for the footer stamp. null when it cannot be reached. */
export async function getHealth(): Promise<{ version: string; commit: string | null } | null> {
  if (!API_URL) return null;
  try {
    const res = await fetch(`${API_URL}/api/health`);
    return res.ok ? await res.json() : null;
  } catch {
    return null;
  }
}

/** null when the API answers; otherwise a message saying why not. Used to warn before the user runs anything. */
export async function checkApi(): Promise<string | null> {
  if (!API_URL) return NOT_CONFIGURED;
  try {
    const res = await fetch(`${API_URL}/api/health`);
    return res.ok ? null : `The CiteSafe server answered with an error (${res.status}).`;
  } catch {
    return unreachable().message;
  }
}

function headers(token?: string | null, json = false): Record<string, string> {
  const h: Record<string, string> = {};
  if (json) h["Content-Type"] = "application/json";
  if (token) h["Authorization"] = `Bearer ${token}`;
  return h;
}

async function errorFrom(res: Response): Promise<ApiError> {
  let detail: unknown = null;
  try {
    detail = (await res.json()).detail;
  } catch {
    /* not JSON */
  }
  if (res.status === 503) return new ApiError("API connection interrupted; please retry.", 503);
  if (res.status === 401) return new ApiError(typeof detail === "string" ? detail : "Please sign in again.", 401);
  const quota = detail && typeof detail === "object" && (detail as { code?: string }).code === "quota_exceeded";
  if (res.status === 402 && quota) {
    const d = detail as { needed: number; available: number };
    return new ApiError(
      `This needs ${d.needed} draft and you have ${d.available}. Accept the suggestion instead (it is free), or add a draft.`,
      402,
      detail,
    );
  }
  const message = typeof detail === "string" ? detail : res.status === 404 ? "Not found." : `Request failed (${res.status}).`;
  return new ApiError(message, res.status, detail);
}

async function request<T>(path: string, init: RequestInit = {}, token?: string | null): Promise<T> {
  assertConfigured();
  let res: Response;
  try {
    res = await fetch(`${API_URL}${path}`, { ...init, headers: { ...headers(token), ...(init.headers as object) } });
  } catch {
    throw unreachable();
  }
  if (!res.ok) throw await errorFrom(res);
  return (await res.json()) as T;
}

const jsonInit = (method: string, body: unknown): RequestInit => ({
  method,
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(body),
});

// ---------- auth ----------

export function loginWithGoogle(credential: string): Promise<{ token: string; user: User }> {
  return request("/api/auth/google", jsonInit("POST", { credential }));
}

export const getMe = (token: string) => request<User>("/api/me", {}, token);

// ---------- verification ----------

/** Parse one SSE block ("data: {...}"); comments (": ping") and malformed blocks give null. */
export function parseSseBlock(block: string): VerifyEvent | null {
  const data = block
    .split(/\r?\n/)
    .filter((line) => line.startsWith("data:"))
    .map((line) => line.slice(5).trimStart())
    .join("\n");
  if (!data) return null;
  let parsed: unknown;
  try {
    parsed = JSON.parse(data);
  } catch {
    return null;
  }
  if (typeof parsed !== "object" || parsed === null || !("type" in parsed)) return null;
  const type = (parsed as { type: unknown }).type;
  const known = [
    "run_started",
    "authorities",
    "needs_brief_context",
    "progress",
    "citation_resolved",
    "case_assist",
    "authority_audit",
    "fortifier",
    "citation_unresolved",
    "completed",
    "quota_exceeded",
    "error",
  ];
  return typeof type === "string" && known.includes(type) ? (parsed as VerifyEvent) : null;
}

/**
 * Verify a brief over Server-Sent Events. `onEvent` is called as each event arrives. Resolves when the
 * stream ends; rejects with ApiError if the request or the connection fails (events already delivered
 * stay delivered). The run itself continues on the server, so the caller can pick it up from history.
 */
export async function verifyStream(
  input: { text: string; file: File | null; brief?: File | null; mode?: "full" | "existence_only" },
  token: string,
  onEvent: (event: VerifyEvent) => void,
  signal?: AbortSignal,
): Promise<void> {
  let init: RequestInit;
  if (input.file || input.brief) {
    const form = new FormData();
    if (input.file) form.append("file", input.file);
    else form.append("text", input.text); // pasted compilation + an uploaded brief
    if (input.brief) form.append("brief", input.brief);
    if (input.mode) form.append("mode", input.mode);
    init = { method: "POST", body: form, headers: headers(token), signal };
  } else {
    init = {
      method: "POST",
      headers: headers(token, true),
      body: JSON.stringify({ text: input.text, mode: input.mode ?? "full" }),
      signal,
    };
  }

  assertConfigured();
  let res: Response;
  try {
    res = await fetch(`${API_URL}/api/vet-stream`, init);
  } catch (e) {
    if (e instanceof DOMException && e.name === "AbortError") throw e;
    throw unreachable();
  }
  if (!res.ok) throw await errorFrom(res);
  const reader = res.body?.getReader();
  if (!reader) throw new ApiError("This browser cannot read streamed responses.");

  const decoder = new TextDecoder();
  let buffer = "";
  try {
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      const blocks = buffer.split(/\r?\n\r?\n/);
      buffer = blocks.pop() ?? "";
      for (const block of blocks) {
        const event = parseSseBlock(block);
        if (event) onEvent(event);
      }
    }
    const last = parseSseBlock(buffer);
    if (last) onEvent(last);
  } catch (e) {
    if (e instanceof DOMException && e.name === "AbortError") throw e;
    throw new ApiError("The connection to the CiteSafe API was lost.");
  }
}

/** Human in the loop: re-verify one citation after the advocate corrected it (and update the stored run). */
export function verifyCitation(
  token: string,
  values: RecheckValues,
  target?: { runId: string; citationId: string },
  strictOriginal = false,
): Promise<RecheckResponse> {
  return request<RecheckResponse>(
    "/api/vet-citation",
    jsonInit("POST", {
      ...values,
      fresh: true,
      run_id: target?.runId,
      citation_id: target?.citationId,
      strict_original: strictOriginal,
    }),
    token,
  );
}

// ---------- history, PDF, memory ----------

export const listHistory = (token: string) => request<{ runs: Run[] }>("/api/history", {}, token);
export const getRun = (token: string, id: string) => request<Run>(`/api/history/${encodeURIComponent(id)}`, {}, token);
export const getSource = (token: string, id: string) =>
  request<RunSource>(`/api/history/${encodeURIComponent(id)}/source`, {}, token);
export const deleteRun = (token: string, id: string) =>
  request<{ status: string }>(`/api/history/${encodeURIComponent(id)}`, { method: "DELETE" }, token);
export const getInsights = (token: string) => request<Insights>("/api/me/insights", {}, token);
export const forgetMemory = (token: string) => request<{ status: string }>("/api/me/memory", { method: "DELETE" }, token);

/** Download the "Seal of Trust" PDF (needs the Bearer token, so a fetch + blob, not a plain link). */
export async function downloadReport(token: string, runId: string): Promise<void> {
  assertConfigured();
  let res: Response;
  try {
    res = await fetch(`${API_URL}/api/runs/${encodeURIComponent(runId)}/pdf`, { headers: headers(token) });
  } catch {
    throw unreachable();
  }
  if (!res.ok) throw await errorFrom(res);
  const url = URL.createObjectURL(await res.blob());
  const a = document.createElement("a");
  a.href = url;
  a.download = `CiteSafe-Report-${runId.slice(0, 8)}.pdf`;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
}

export function contact(body: { name: string; email: string; message: string }) {
  return request<{ status: string }>("/api/contact", jsonInit("POST", body));
}
