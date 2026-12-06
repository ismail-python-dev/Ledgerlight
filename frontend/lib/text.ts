/** Plain-language wording for everything the API reports (spec: "every status is a plain sentence"). */
import type { DocumentDetail, Severity, StatusOut } from "./types";

const SHEET_TYPES = new Set(["xlsx", "xls", "csv"]);
const IMAGE_TYPES = new Set(["jpg", "png", "tiff"]);
const plural = (n: number, one: string, many: string) => `${n} ${n === 1 ? one : many}`;

export function stageSentence(s: StatusOut, fileType: string): string {
  switch (s.stage) {
    case "queued":
      return "Waiting to start";
    case "reading":
      if (SHEET_TYPES.has(fileType)) return `Reading ${plural(s.sheet_count ?? 1, "sheet", "sheets")}`;
      if (IMAGE_TYPES.has(fileType)) return "Reading the image with text recognition";
      if (!s.pages_total) return "Opening the file";
      // pages are read in parallel, so the count of finished pages is the honest number
      return `Reading page ${Math.max(1, s.pages_done)} of ${s.pages_total}${
        s.ocr_pages > 0 ? " (text recognition on scanned pages)" : ""}`;
    case "extracting":
      return s.invoices_total
        ? `Extracting invoice ${Math.min(s.invoices_done + 1, s.invoices_total)} of ${s.invoices_total}`
        : "Extracting invoice details";
    case "checking":
      return "Checking totals and duplicates";
    case "indexing":
    case "done":
      return "Finishing up";
    case "failed":
      return errorSentence(s.error_code, s.error);
  }
}

/** 0..1 progress for a processing document, from its real stage counters. */
export function stageProgress(s: StatusOut): number {
  switch (s.stage) {
    case "queued": return 0.02;
    case "reading": return s.pages_total ? 0.05 + (s.pages_done / s.pages_total) * 0.45 : 0.1;
    case "extracting": return 0.5 + (s.invoices_total ? (s.invoices_done / s.invoices_total) * 0.4 : 0.1);
    case "checking": return 0.93;
    case "indexing": return 0.97;
    default: return 1;
  }
}

export type ResultSentence = { line: string; badge?: { tone: "review" | "ok"; text: string }; reason?: string };

export function resultSentence(d: Pick<DocumentDetail, "invoices">): ResultSentence {
  const n = d.invoices.length;
  if (n === 0) return { line: "No invoice found in this file" };
  const review = d.invoices.filter((i) => i.needs_review);
  const k = review.length;
  const found = `${plural(n, "invoice", "invoices")} found.`;
  if (k === 0) return { line: `${found} All passed every check.`, badge: { tone: "ok", text: "All checks passed" } };
  return {
    line: `${found} ${n - k} passed every check.`,
    badge: { tone: "review", text: `${k} ${k === 1 ? "needs" : "need"} your review` },
    reason: review.find((i) => i.top_issue)?.top_issue ?? undefined,
  };
}

const ERROR_SENTENCES: Record<string, string> = {
  encrypted: "This PDF is password-protected, so it can't be read.",
  empty: "This file is empty.",
  type_mismatch: "This file's content doesn't match its extension.",
  too_many_pages: "This file has more pages than the limit (2,000).",
  unreadable_image: "This image is damaged or incomplete.",
  unreadable_spreadsheet: "This spreadsheet is damaged or incomplete.",
  corrupt: "This file is damaged and couldn't be opened.",
  queue_unavailable: "Processing couldn't start. Try again in a moment.",
  gave_up: "Processing kept failing on this file. Try again later.",
};

// same fragments as backend pipeline.ERROR_CODES, for documents stored before codes existed
const RAW_FRAGMENTS: Array<[string, string]> = [
  ["encrypted pdf", "encrypted"], ["empty file", "empty"], ["content does not match extension", "type_mismatch"],
  ["too many pages", "too_many_pages"], ["unreadable image", "unreadable_image"],
  ["unreadable spreadsheet", "unreadable_spreadsheet"], ["could not queue", "queue_unavailable"],
  ["gave up", "gave_up"], ["failed after retries", "gave_up"], ["internal error", "internal"],
  ["corrupt", "corrupt"],
];

function effectiveCode(code: string | null, raw: string | null): string | null {
  if (code) return code;
  const text = (raw ?? "").toLowerCase();
  return RAW_FRAGMENTS.find(([fragment]) => text.includes(fragment))?.[1] ?? null;
}

export function errorSentence(code: string | null, raw: string | null): string {
  const c = effectiveCode(code, raw);
  return (c && ERROR_SENTENCES[c]) || raw || "Processing failed.";
}

/** Retrying only helps when the failure was temporary; a damaged or locked file stays damaged. */
export function canRetry(code: string | null, raw: string | null): boolean {
  const c = effectiveCode(code, raw);
  return c === null || c === "queue_unavailable" || c === "gave_up" || c === "internal";
}

/** Backend snippets mark matches as «…». */
export function highlightSnippet(s: string): Array<{ text: string; hit: boolean }> {
  const out: Array<{ text: string; hit: boolean }> = [];
  let hit = false;
  let buf = "";
  for (const ch of s) {
    if (ch === "«" || ch === "»") {
      if (buf) out.push({ text: buf, hit });
      buf = "";
      hit = ch === "«";
      continue;
    }
    buf += ch;
  }
  if (buf) out.push({ text: buf, hit });
  return out;
}

let currencies: Set<string> | null = null;
function knownCurrency(code: string): boolean {
  currencies ??= new Set(typeof Intl.supportedValuesOf === "function" ? Intl.supportedValuesOf("currency") : []);
  return currencies.has(code);
}

export function money(amount: string | null, currency: string | null): string {
  if (amount === null || amount === undefined || amount === "") return "—";
  const n = Number(amount);
  if (!Number.isFinite(n)) return amount;
  if (currency && knownCurrency(currency)) {
    return new Intl.NumberFormat("en-GB", { style: "currency", currency, currencyDisplay: "narrowSymbol" }).format(n);
  }
  const plain = new Intl.NumberFormat("en-GB", { minimumFractionDigits: 2, maximumFractionDigits: 2, useGrouping: true })
    .format(n).replace(/,/g, currency ? "," : "");
  return currency ? `${plain} ${currency}` : n.toFixed(2);
}

export function relativeTime(iso: string, now: Date = new Date()): string {
  const t = new Date(iso);
  const sec = (now.getTime() - t.getTime()) / 1000;
  if (sec < 60) return "just now";
  if (sec < 3600) return `${Math.floor(sec / 60)} min ago`;
  const sameDay = t.toDateString() === now.toDateString();
  if (sameDay) return `${Math.floor(sec / 3600)} h ago`;
  const y = new Date(now);
  y.setDate(now.getDate() - 1);
  if (t.toDateString() === y.toDateString()) return "yesterday";
  return t.toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric" });
}

export function formatDate(iso: string | null): string {
  if (!iso) return "—";
  return new Date(`${iso}T00:00:00`).toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric" });
}

export const issueTone = (severity: Severity): "error" | "review" => (severity === "error" ? "error" : "review");

/** Tone of an invoice summary: a warning that needs no review is neutral (grey), never green. */
export function cardTone(i: { error_count: number; needs_review: boolean; issue_count: number }): "error" | "review" | "idle" | "ok" {
  if (i.error_count > 0) return "error";
  if (i.needs_review) return "review";
  return i.issue_count > 0 ? "idle" : "ok";
}
