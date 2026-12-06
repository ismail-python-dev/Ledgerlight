import { fireEvent, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { DocumentOut } from "@/lib/types";
import { renderWithQuery } from "./helpers";

vi.mock("next/navigation", () => ({ usePathname: () => "/documents", useRouter: () => ({ push: vi.fn() }),
  useSearchParams: () => new URLSearchParams() }));
vi.mock("@/lib/api", async (orig) => ({
  ...(await orig<typeof import("@/lib/api")>()),
  getStatus: vi.fn(),
  reprocess: vi.fn(),
  listDocuments: vi.fn(),
  failedJobs: vi.fn(),
}));
import * as api from "@/lib/api";
import DocumentRow from "@/components/documents/DocumentRow";
import DocumentsPage from "@/app/documents/page";

const doc = (o: Partial<DocumentOut>): DocumentOut => ({
  id: 1, filename: "march.pdf", file_type: "pdf", size_bytes: 1000, page_count: 3, status: "completed", error: null,
  error_code: null, created_at: new Date().toISOString(), updated_at: new Date().toISOString(), invoice_count: 2, ...o,
});

beforeEach(() => vi.clearAllMocks());

describe("DocumentRow", () => {
  it("shows a plain status for each state", async () => {
    vi.mocked(api.getStatus).mockResolvedValue({ status: "processing", stage: "reading", pages_total: 3, pages_done: 1,
      ocr_pages: 0, sheet_count: null, invoices_total: 0, invoices_done: 0, error: null, error_code: null });
    const { rerender } = renderWithQuery(<DocumentRow doc={doc({})} />);
    expect(screen.getByText("All checks passed")).toBeInTheDocument();
    expect(screen.getByText("2 invoices")).toBeInTheDocument();
    expect(screen.getByText("3 pages")).toBeInTheDocument();
    rerender(<DocumentRow doc={doc({ status: "needs_review" })} />);
    expect(screen.getByText("Needs review")).toBeInTheDocument();
    rerender(<DocumentRow doc={doc({ status: "processing", invoice_count: 0 })} />);
    expect(await screen.findByText("Reading page 1 of 3")).toBeInTheDocument();
    rerender(<DocumentRow doc={doc({ status: "failed", error: "encrypted PDF", error_code: "encrypted", invoice_count: 0 })} />);
    expect(screen.getByText("This PDF is password-protected, so it can't be read.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /reprocess/i })).toBeNull();
  });

  it("spreadsheets count sheets, not pages", () => {
    renderWithQuery(<DocumentRow doc={doc({ file_type: "xlsx", page_count: 2 })} />);
    expect(screen.getByText("2 sheets")).toBeInTheDocument();
  });

  it("a retryable failed row offers reprocess and calls the api", async () => {
    vi.mocked(api.reprocess).mockResolvedValue(doc({ status: "queued" }));
    renderWithQuery(<DocumentRow doc={doc({ id: 9, status: "failed", error: "extract failed after retries: x", error_code: "gave_up" })} />);
    fireEvent.click(screen.getByRole("button", { name: /reprocess/i }));
    await waitFor(() => expect(api.reprocess).toHaveBeenCalledWith(9));
  });
});

describe("Documents page", () => {
  it("empty list invites an upload", async () => {
    vi.mocked(api.listDocuments).mockResolvedValue({ items: [], total: 0 });
    vi.mocked(api.failedJobs).mockResolvedValue([]);
    renderWithQuery(<DocumentsPage />);
    expect(await screen.findByText("No documents yet")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Upload documents" })).toHaveAttribute("href", "/");
  });

  it("failed jobs panel lists failures in words", async () => {
    vi.mocked(api.listDocuments).mockResolvedValue({ items: [doc({})], total: 1 });
    vi.mocked(api.failedJobs).mockResolvedValue([{ id: 1, document_id: 1, filename: "march.pdf", stage: "page", page_no: 7,
      status: "failed", attempts: 1, error: "corrupt PDF: page 7 cannot be read", started_at: null, finished_at: null }]);
    renderWithQuery(<DocumentsPage />);
    fireEvent.click(await screen.findByRole("button", { name: /1 failed step/i }));
    expect(screen.getByText(/page 7 couldn't be read/i)).toBeInTheDocument();
  });

  it("api error shows a retry", async () => {
    vi.mocked(api.listDocuments).mockRejectedValue(new api.ApiError(502, "The processing service is not reachable."));
    vi.mocked(api.failedJobs).mockResolvedValue([]);
    renderWithQuery(<DocumentsPage />);
    expect(await screen.findByRole("alert")).toHaveTextContent("not reachable");
    expect(screen.getByRole("button", { name: "Try again" })).toBeInTheDocument();
  });
});
