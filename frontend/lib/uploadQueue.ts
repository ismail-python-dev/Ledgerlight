"use client";

/**
 * Upload queue: one request per file (true per-file progress), at most 3 at a time,
 * waiting on HTTP 429 for Retry-After. Survives a reload via sessionStorage (files that
 * were still sending cannot be resumed and are marked so).
 */
import { createContext, createElement, useCallback, useContext, useEffect, useReducer, useRef, useState, type ReactNode } from "react";
import { API_BASE } from "./api";
import type { UploadResult } from "./types";

export type QState = "waiting" | "sending" | "rate_limited" | "sent" | "rejected" | "error";

export type QItem = {
  key: string;
  file?: File;
  name: string;
  size: number;
  state: QState;
  progress: number; // 0..1 of bytes sent
  docId?: number;
  duplicateOf?: number;
  error?: string;
  retryAt?: number;
};

export type QAction =
  | { type: "add"; files: File[] }
  | { type: "sending"; key: string }
  | { type: "progress"; key: string; p: number }
  | { type: "sent"; key: string; result: UploadResult }
  | { type: "rejected"; key: string; message: string }
  | { type: "rateLimited"; key: string; retryAt: number }
  | { type: "failed"; key: string; message: string }
  | { type: "restore"; items: QItem[] }
  | { type: "dismiss"; key: string };

let counter = 0;
const keyFor = (f: File) => `${Date.now().toString(36)}-${(counter++).toString(36)}-${f.name}`;
const update = (items: QItem[], key: string, patch: Partial<QItem>) =>
  items.map((i) => (i.key === key ? { ...i, ...patch } : i));

export function queueReducer(items: QItem[], a: QAction): QItem[] {
  switch (a.type) {
    case "add":
      return [...items, ...a.files.map((f) => ({ key: keyFor(f), file: f, name: f.name, size: f.size,
                                                  state: "waiting" as const, progress: 0 }))];
    case "sending":
      return update(items, a.key, { state: "sending", progress: 0, retryAt: undefined });
    case "progress":
      return update(items, a.key, { progress: Math.max(0, Math.min(1, a.p)) });
    case "sent":
      if (a.result.status === "rejected" || a.result.id === null) {
        return update(items, a.key, { state: "rejected", error: a.result.error ?? "This file was not accepted.", file: undefined });
      }
      return update(items, a.key, { state: "sent", progress: 1, docId: a.result.id,
                                    duplicateOf: a.result.duplicate_of ?? undefined, file: undefined });
    case "rejected":
      return update(items, a.key, { state: "rejected", error: a.message, file: undefined });
    case "rateLimited":
      return update(items, a.key, { state: "rate_limited", retryAt: a.retryAt, progress: 0 });
    case "failed":
      return update(items, a.key, { state: "error", error: a.message });
    case "restore":
      return a.items.map((i) =>
        i.state === "sent" || i.state === "rejected"
          ? { ...i, file: undefined }
          : { ...i, file: undefined, state: "error" as const, error: "Upload was interrupted by a page reload. Drop the file again." });
    case "dismiss":
      return items.filter((i) => i.key !== a.key);
  }
}

export function nextToSend(items: QItem[], now: number, max = 3): QItem[] {
  const busy = items.filter((i) => i.state === "sending").length;
  const ready = items.filter((i) => i.file && (i.state === "waiting" || (i.state === "rate_limited" && (i.retryAt ?? 0) <= now)));
  return ready.slice(0, Math.max(0, max - busy));
}

export const toPersisted = (items: QItem[]) =>
  items.map(({ key, name, size, state, progress, docId, duplicateOf, error }) =>
    ({ key, name, size, state, progress, docId, duplicateOf, error }));

type SendResult = { status: number; body: unknown; retryAfter?: number };

/** XMLHttpRequest (not fetch) because only XHR reports upload progress. */
export function sendFile(file: File, onProgress: (p: number) => void): Promise<SendResult> {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open("POST", `${API_BASE}/documents`);
    xhr.upload.onprogress = (e) => e.lengthComputable && onProgress(e.loaded / e.total);
    xhr.onload = () => {
      let body: unknown = null;
      try { body = JSON.parse(xhr.responseText); } catch { /* not JSON */ }
      const ra = Number(xhr.getResponseHeader("retry-after"));
      resolve({ status: xhr.status, body, retryAfter: Number.isFinite(ra) && ra > 0 ? ra : undefined });
    };
    xhr.onerror = () => reject(new Error("The upload was interrupted. Check your connection and try again."));
    const form = new FormData();
    form.append("files", file, file.name);
    xhr.send(form);
  });
}

const STORAGE_KEY = "ledgerlight.queue";

const IN_FLIGHT: QState[] = ["waiting", "sending", "rate_limited"];

/** Page heading for the upload screen: only says "you can leave" once nothing is still to be sent. */
export function uploadHeadline(items: QItem[]): { title: string; sub: string } {
  return items.some((i) => IN_FLIGHT.includes(i.state))
    ? { title: "Uploading your documents", sub: "Keep this tab open until the uploads finish. You can use the rest of Ledgerlight meanwhile." }
    : { title: "Reading your documents", sub: "You can leave this page; processing continues in the background." };
}

type QueueApi = { items: QItem[]; add: (files: File[]) => void; dismiss: (key: string) => void; ready: boolean };
const QueueContext = createContext<QueueApi | null>(null);

/** Lives in the root layout, so uploads keep going while the user moves between pages. */
export function UploadQueueProvider({ children }: { children: ReactNode }) {
  return createElement(QueueContext.Provider, { value: useQueueState() }, children);
}

export function useUploadQueue(): QueueApi {
  const q = useContext(QueueContext);
  if (!q) throw new Error("useUploadQueue must be used inside UploadQueueProvider");
  return q;
}

function useQueueState(): QueueApi {
  const [items, dispatch] = useReducer(queueReducer, []);
  const restored = useRef(false);
  // false until the saved queue is read, so the page doesn't flash its empty state first
  const [ready, setReady] = useState(false);

  useEffect(() => {
    if (restored.current) return;
    restored.current = true;
    try {
      const saved = sessionStorage.getItem(STORAGE_KEY);
      if (saved) dispatch({ type: "restore", items: JSON.parse(saved) });
    } catch { /* storage unavailable */ }
    setReady(true);
  }, []);

  useEffect(() => {
    if (!restored.current) return;
    try { sessionStorage.setItem(STORAGE_KEY, JSON.stringify(toPersisted(items))); } catch { /* ignore */ }
  }, [items]);

  // the send loop: start whatever may start now; wake up again for rate-limited items
  useEffect(() => {
    const now = Date.now();
    for (const item of nextToSend(items, now)) {
      const { key, file } = item;
      if (!file) continue;
      dispatch({ type: "sending", key });
      sendFile(file, (p) => dispatch({ type: "progress", key, p }))
        .then(({ status, body, retryAfter }) => {
          const detail = (body as { detail?: string } | null)?.detail;
          if (status === 429) dispatch({ type: "rateLimited", key, retryAt: Date.now() + (retryAfter ?? 5) * 1000 });
          else if (status === 202) dispatch({ type: "sent", key, result: (body as UploadResult[])[0] });
          else if (status === 413 || status === 415 || status === 422) dispatch({ type: "rejected", key, message: detail ?? "This file was not accepted." });
          else dispatch({ type: "failed", key, message: detail ?? `Upload failed (status ${status}).` });
        })
        .catch((e: Error) => dispatch({ type: "failed", key, message: e.message }));
    }
    const waits = items.filter((i) => i.state === "rate_limited").map((i) => (i.retryAt ?? now) - now);
    if (waits.length === 0) return;
    // no-op update that re-renders, so rate-limited items are re-checked when their wait is over
    const t = setTimeout(() => dispatch({ type: "progress", key: "__tick__", p: 0 }), Math.max(250, Math.min(...waits)));
    return () => clearTimeout(t);
  }, [items]);

  // closing or reloading the tab would cut uploads off: ask first
  const sending = items.some((i) => IN_FLIGHT.includes(i.state));
  useEffect(() => {
    if (!sending) return;
    const warn = (e: BeforeUnloadEvent) => { e.preventDefault(); };
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [sending]);

  const add = useCallback((files: File[]) => { if (files.length) dispatch({ type: "add", files }); }, []);
  const dismiss = useCallback((key: string) => dispatch({ type: "dismiss", key }), []);
  return { items, add, dismiss, ready };
}
