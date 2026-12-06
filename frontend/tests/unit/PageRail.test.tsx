import { fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import PageRail from "@/components/source/PageRail";
import { summarizeJobs } from "@/components/source/Timeline";
import type { DocumentDetail, JobOut } from "@/lib/types";
import { renderWithQuery } from "./helpers";

vi.mock("next/navigation", () => ({ useParams: () => ({ id: "3" }), usePathname: () => "/documents/3",
  useRouter: () => ({ push: vi.fn() }) }));
vi.mock("@/lib/api", async (orig) => ({ ...(await orig<typeof import("@/lib/api")>()), getDocument: vi.fn(), tables: vi.fn(),
  getStatus: vi.fn() }));
import * as api from "@/lib/api";
import DocumentPage from "@/app/documents/[id]/page";

beforeEach(() => vi.clearAllMocks());

describe("PageRail", () => {
  it("mounts only nearby thumbnails for 1000 pages", () => {
    const { container } = render(<PageRail docId={1} pageCount={1000} current={1} onSelect={() => {}} />);
    const imgs = container.querySelectorAll("img");
    expect(imgs.length).toBeGreaterThan(0);
    expect(imgs.length).toBeLessThan(40);
    expect(imgs[0].getAttribute("src")).toBe("/api/proxy/documents/1/pages/1/image?width=200");
  });

  it("marks the highlighted range and selects a page", () => {
    const onSelect = vi.fn();
    render(<PageRail docId={1} pageCount={5} current={1} highlight={[2, 3]} onSelect={onSelect} />);
    expect(screen.getByRole("button", { name: "Page 2" })).toHaveAttribute("data-highlight", "true");
    expect(screen.getByRole("button", { name: "Page 4" })).not.toHaveAttribute("data-highlight", "true");
    fireEvent.click(screen.getByRole("button", { name: "Page 3" }));
    expect(onSelect).toHaveBeenCalledWith(3);
  });
});

describe("summarizeJobs", () => {
  const job = (o: Partial<JobOut>): JobOut => ({ id: 1, stage: "page", page_no: 1, status: "succeeded", attempts: 1, error: null,
    started_at: "2026-12-06T10:00:00Z", finished_at: "2026-12-06T10:00:02Z", ...o });
  it("groups the current run by stage and lists failed pages", () => {
    const rows = summarizeJobs([
      job({ id: 1, stage: "ingest", page_no: null }), job({ id: 2, page_no: 1 }),
      job({ id: 3, page_no: 2, status: "failed", error: "corrupt PDF: page 2 cannot be read", finished_at: "2026-12-06T10:00:05Z" }),
      job({ id: 4, stage: "extract", page_no: 1 }), job({ id: 5, stage: "finalize", page_no: null }),
    ]);
    expect(rows.map((r) => r.label)).toEqual(["Opened the file", "Read 2 pages", "Extracted 1 invoice", "Checked totals and duplicates"]);
    expect(rows[1].problems).toEqual(["Page 2 couldn't be read"]);
    expect(rows[1].seconds).toBe(5);
  });
  it("ignores earlier runs before a reprocess", () => {
    const rows = summarizeJobs([job({ id: 1, stage: "ingest", page_no: null, status: "failed" }),
      job({ id: 9, stage: "ingest", page_no: null })]);
    expect(rows).toHaveLength(1);
    expect(rows[0].problems).toEqual([]);
  });
});

describe("Document page", () => {
  const base = { id: 3, size_bytes: 10, status: "completed", error: null, error_code: null, created_at: "2026-12-06T10:00:00Z",
    updated_at: "2026-12-06T10:00:00Z", invoice_count: 1, jobs: [],
    invoices: [{ id: 11, page_start: 1, page_end: 1, sheet_name: "AP", invoice_number: "INV-1", invoice_date: "2026-03-15",
      supplier_name: "Acme", total: "120.00", currency: "GBP", needs_review: false, issue_count: 0, error_count: 0, top_issue: null }] };

  it("spreadsheet document shows tables not page images", async () => {
    vi.mocked(api.getDocument).mockResolvedValue({ ...base, filename: "ap.xlsx", file_type: "xlsx", page_count: 1 } as DocumentDetail);
    vi.mocked(api.tables).mockResolvedValue([{ sheet: "AP", header: ["Invoice No", "Total"], rows: [["INV-1", "120"]] }]);
    const { container } = renderWithQuery(<DocumentPage />);
    expect(await screen.findByRole("cell", { name: "INV-1" })).toBeInTheDocument();
    expect(container.querySelector('img[src*="/image"]')).toBeNull();
    expect(screen.getByText("INV-1", { selector: "h3 *, h3" })).toBeInTheDocument();
  });

  it("pdf document shows the page viewer and invoice cards", async () => {
    vi.mocked(api.getDocument).mockResolvedValue({ ...base, filename: "a.pdf", file_type: "pdf", page_count: 2 } as DocumentDetail);
    renderWithQuery(<DocumentPage />);
    expect(await screen.findByAltText("Page 1 of 2")).toHaveAttribute("src", "/api/proxy/documents/3/pages/1/image?width=1200");
    expect(screen.getByRole("link", { name: /INV-1/ })).toHaveAttribute("href", "/invoices/11");
  });
});

describe("invoice card tone", () => {
  it("a harmless warning is neutral, not green", async () => {
    const { cardTone } = await import("@/lib/text");
    expect(cardTone({ error_count: 0, needs_review: false, issue_count: 1 })).toBe("idle");
    expect(cardTone({ error_count: 1, needs_review: true, issue_count: 1 })).toBe("error");
    expect(cardTone({ error_count: 0, needs_review: true, issue_count: 1 })).toBe("review");
    expect(cardTone({ error_count: 0, needs_review: false, issue_count: 0 })).toBe("ok");
  });
});
