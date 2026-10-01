import type { VetResponse } from "./types";

export const API_URL = (process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000").replace(/\/$/, "");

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
