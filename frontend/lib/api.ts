/** Typed client for the backend, always through the server-side proxy (the key stays on the server). */
export const API_BASE = "/api/proxy";

export class ApiError extends Error {
  constructor(public status: number, public detail: string) {
    super(detail);
    this.name = "ApiError";
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let res: Response;
  try {
    res = await fetch(`${API_BASE}/${path}`, { cache: "no-store", ...init });
  } catch {
    throw new ApiError(0, "Can't reach the server. Check your connection and try again.");
  }
  if (!res.ok) {
    let detail = `Something went wrong (status ${res.status}).`;
    try {
      const body = await res.json();
      if (typeof body?.detail === "string") detail = body.detail;
    } catch {
      /* not JSON */
    }
    throw new ApiError(res.status, detail);
  }
  return (await res.json()) as T;
}

export const getJson = <T>(path: string) => request<T>(path);
export const postJson = <T>(path: string, body?: unknown) =>
  request<T>(path, {
    method: "POST",
    headers: body === undefined ? undefined : { "content-type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
export const patchJson = <T>(path: string, body: unknown) =>
  request<T>(path, { method: "PATCH", headers: { "content-type": "application/json" }, body: JSON.stringify(body) });

// ---------------------------------------------------------------- endpoints
import type {
  DocumentDetail, DocumentList, FailedJob, InvoiceOut, InvoicePatch, SearchHit, SearchParams, SheetTable, Stats,
  StatusOut, DocumentOut,
} from "./types";

function qs(params: Record<string, unknown>): string {
  const sp = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) {
    if (v === undefined || v === null || v === "") continue;
    sp.set(k, String(v));
  }
  const s = sp.toString();
  return s ? `?${s}` : "";
}

export const listDocuments = (p: { status?: string; q?: string; limit?: number; offset?: number } = {}) =>
  getJson<DocumentList>(`documents${qs(p)}`);
export const getDocument = (id: number) => getJson<DocumentDetail>(`documents/${id}`);
export const getStatus = (id: number) => getJson<StatusOut>(`documents/${id}/status`);
export const reprocess = (id: number) => postJson<DocumentOut>(`documents/${id}/reprocess`);
export const getInvoice = (id: number) => getJson<InvoiceOut>(`invoices/${id}`);
export const patchInvoice = (id: number, body: InvoicePatch) => patchJson<InvoiceOut>(`invoices/${id}`, body);
export const search = (p: SearchParams) => getJson<SearchHit[]>(`search${qs(p as Record<string, unknown>)}`);
export const stats = () => getJson<Stats>("stats");
export const failedJobs = () => getJson<FailedJob[]>("jobs");
export const tables = (id: number) => getJson<SheetTable[]>(`documents/${id}/tables`);
export const fileUrl = (id: number) => `${API_BASE}/documents/${id}/file`;
export const pageImageUrl = (id: number, page: number, width = 1200) =>
  `${API_BASE}/documents/${id}/pages/${page}/image?width=${width}`;
