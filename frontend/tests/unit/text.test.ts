import { describe, expect, it } from "vitest";
import { errorSentence, highlightSnippet, money, relativeTime, resultSentence, stageSentence } from "@/lib/text";
import type { DocumentDetail, StatusOut } from "@/lib/types";

const st = (o: Partial<StatusOut>): StatusOut => ({
  status: "processing", stage: "reading", pages_total: 40, pages_done: 7, ocr_pages: 0, sheet_count: null,
  invoices_total: 0, invoices_done: 0, error: null, error_code: null, ...o,
});

describe("stageSentence", () => {
  it("reading pdf with ocr", () => {
    expect(stageSentence(st({ ocr_pages: 3 }), "pdf")).toBe("Reading page 7 of 40 (text recognition on scanned pages)");
    expect(stageSentence(st({}), "pdf")).toBe("Reading page 7 of 40");
  });
  it("reading image and sheets with singular", () => {
    expect(stageSentence(st({}), "png")).toBe("Reading the image with text recognition");
    expect(stageSentence(st({ sheet_count: 1 }), "xlsx")).toBe("Reading 1 sheet");
    expect(stageSentence(st({ sheet_count: 3 }), "csv")).toBe("Reading 3 sheets");
  });
  it("extracting caps at total", () => {
    expect(stageSentence(st({ stage: "extracting", invoices_done: 2, invoices_total: 12 }), "pdf")).toBe("Extracting invoice 3 of 12");
    expect(stageSentence(st({ stage: "extracting", invoices_done: 12, invoices_total: 12 }), "pdf")).toBe("Extracting invoice 12 of 12");
  });
  it("other stages", () => {
    expect(stageSentence(st({ stage: "queued" }), "pdf")).toBe("Waiting to start");
    expect(stageSentence(st({ stage: "checking" }), "pdf")).toBe("Checking totals and duplicates");
    expect(stageSentence(st({ stage: "indexing" }), "pdf")).toBe("Finishing up");
  });
});

const doc = (invoices: Array<{ needs_review: boolean; top_issue?: string | null }>): DocumentDetail =>
  ({ invoices: invoices.map((i, n) => ({ id: n + 1, top_issue: null, ...i })) }) as unknown as DocumentDetail;

describe("resultSentence", () => {
  it("with review", () => {
    const r = resultSentence(doc([{ needs_review: false }, { needs_review: true, top_issue: "subtotal 100 + tax 20 = 120, but total is 125" }]));
    expect(r.line).toBe("2 invoices found. 1 passed every check.");
    expect(r.badge).toEqual({ tone: "review", text: "1 needs your review" });
    expect(r.reason).toBe("subtotal 100 + tax 20 = 120, but total is 125");
  });
  it("all passed", () => {
    expect(resultSentence(doc([{ needs_review: false }])).line).toBe("1 invoice found. All passed every check.");
    expect(resultSentence(doc([{ needs_review: false }])).badge).toEqual({ tone: "ok", text: "All checks passed" });
  });
  it("none found", () => {
    expect(resultSentence(doc([])).line).toBe("No invoice found in this file");
  });
  it("plural needs review", () => {
    expect(resultSentence(doc([{ needs_review: true }, { needs_review: true }])).badge?.text).toBe("2 need your review");
  });
});

describe("errorSentence", () => {
  it("known code", () => {
    expect(errorSentence("encrypted", "encrypted PDF")).toBe("This PDF is password-protected, so it can't be read.");
    expect(errorSentence("type_mismatch", null)).toBe("This file's content doesn't match its extension.");
  });
  it("unknown falls back to raw", () => {
    expect(errorSentence("internal", "internal error in finalize: Boom")).toBe("internal error in finalize: Boom");
    expect(errorSentence(null, null)).toBe("Processing failed.");
  });
});

describe("highlightSnippet", () => {
  it("splits marks", () => {
    expect(highlightSnippet("a «b» c")).toEqual([
      { text: "a ", hit: false }, { text: "b", hit: true }, { text: " c", hit: false }]);
  });
  it("unbalanced marks are safe", () => {
    expect(highlightSnippet("a «b c")).toEqual([{ text: "a ", hit: false }, { text: "b c", hit: true }]);
    expect(highlightSnippet("")).toEqual([]);
  });
});

describe("money", () => {
  it("formats with currency or plain", () => {
    expect(money("1234.5", "GBP")).toBe("£1,234.50");
    expect(money("120.00", null)).toBe("120.00");
    expect(money(null, "USD")).toBe("—");
    expect(money("5", "XYZ")).toBe("5.00 XYZ");
  });
});

describe("relativeTime", () => {
  const now = new Date("2026-12-06T12:00:00Z");
  it("buckets", () => {
    expect(relativeTime("2026-12-06T11:59:40Z", now)).toBe("just now");
    expect(relativeTime("2026-12-06T11:55:00Z", now)).toBe("5 min ago");
    expect(relativeTime("2026-12-06T09:00:00Z", now)).toBe("3 h ago");
    expect(relativeTime("2026-12-05T10:00:00Z", now)).toBe("yesterday");
    expect(relativeTime("2026-11-20T10:00:00Z", now)).toBe("20 Nov 2026");
  });
});

describe("errors without a stored code (documents processed before codes existed)", () => {
  it("infers the sentence from the raw message", () => {
    expect(errorSentence(null, "encrypted PDF")).toBe("This PDF is password-protected, so it can't be read.");
    expect(errorSentence(null, "content does not match extension")).toBe("This file's content doesn't match its extension.");
  });
});

describe("canRetry", () => {
  it("only temporary failures are worth retrying", async () => {
    const { canRetry } = await import("@/lib/text");
    expect(canRetry("encrypted", "encrypted PDF")).toBe(false);
    expect(canRetry(null, "encrypted PDF")).toBe(false);
    expect(canRetry("corrupt", null)).toBe(false);
    expect(canRetry("queue_unavailable", null)).toBe(true);
    expect(canRetry("gave_up", null)).toBe(true);
    expect(canRetry("internal", "internal error in finalize: x")).toBe(true);
  });
});
