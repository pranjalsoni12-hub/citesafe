import type { RecheckResponse, RecheckValues, VetEvent, VetResponse } from "./types";

/** The first http(s) URL in the setting: survives a Markdown link like "[https://x](https://x)" pasted into env. */
export function cleanBaseUrl(raw: string | undefined): string {
  const m = (raw ?? "").match(/https?:\/\/[^\s\]\)\[]+/);
  return (m ? m[0] : "http://localhost:8000").replace(/\/+$/, "");
}

export const API_URL = cleanBaseUrl(process.env.NEXT_PUBLIC_API_URL);

export class ApiError extends Error {}

async function request<T>(path: string, init: RequestInit): Promise<T> {
  let res: Response;
  try {
    res = await fetch(`${API_URL}${path}`, init);
  } catch {
    throw new ApiError("Cannot reach the CiteSafe API. Check that the backend is running and try again.");
  }
  if (!res.ok) {
    if (res.status === 503) throw new ApiError("API connection interrupted; please retry.");
    let detail = "";
    try {
      const body = await res.json();
      detail = typeof body.detail === "string" ? body.detail : "Please check your input.";
    } catch {
      /* non-JSON error body */
    }
    throw new ApiError(detail || `Request failed (${res.status}).`);
  }
  return (await res.json()) as T;
}

/** Vet pasted text (JSON) or an uploaded PDF/DOCX/TXT (multipart). A file wins over text. */
export function vet(input: { text: string; file: File | null }): Promise<VetResponse> {
  if (input.file) {
    const form = new FormData();
    form.append("file", input.file);
    return request<VetResponse>("/api/vet", { method: "POST", body: form });
  }
  return request<VetResponse>("/api/vet", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ text: input.text }),
  });
}

export function contact(body: { name: string; email: string; message: string }) {
  return request<{ status: string }>("/api/contact", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
}
const UNREACHABLE = "Cannot reach the CiteSafe API. Check that the backend is running and try again.";

/** Parse one SSE block ("data: {...}"); comments (": ping") and malformed blocks give null. */
export function parseSseBlock(block: string): VetEvent | null {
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
  const known = ["progress", "citation_resolved", "citation_unresolved", "completed", "error"];
  return typeof type === "string" && known.includes(type) ? (parsed as VetEvent) : null;
}

/**
 * Vet a brief over Server-Sent Events. `onEvent` is called as each event arrives. Resolves when the
 * stream ends; rejects with ApiError if the request or the connection fails (events already delivered
 * stay delivered, so the caller can keep partial results).
 */
export async function vetStream(
  input: { text: string; file: File | null },
  onEvent: (event: VetEvent) => void,
  signal?: AbortSignal,
): Promise<void> {
  let init: RequestInit;
  if (input.file) {
    const form = new FormData();
    form.append("file", input.file);
    init = { method: "POST", body: form, signal };
  } else {
    init = {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ text: input.text }),
      signal,
    };
  }

  let res: Response;
  try {
    res = await fetch(`${API_URL}/api/vet-stream`, init);
  } catch (e) {
    if (e instanceof DOMException && e.name === "AbortError") throw e;
    throw new ApiError(UNREACHABLE);
  }
  if (!res.ok) {
    let detail = "";
    try {
      const body = await res.json();
      detail = typeof body.detail === "string" ? body.detail : "";
    } catch {
      /* not JSON */
    }
    throw new ApiError(detail || (res.status === 404 ? "The CiteSafe API address looks wrong (404)." : `Request failed (${res.status}).`));
  }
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

/** Human-in-the-loop: re-verify one citation after the advocate corrected it. */
export function vetCitation(values: RecheckValues): Promise<RecheckResponse> {
  return request<RecheckResponse>("/api/vet-citation", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ ...values, fresh: true }),
  });
}
