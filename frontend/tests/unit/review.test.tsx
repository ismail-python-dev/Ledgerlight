import { screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { SearchHit } from "@/lib/types";
import { renderWithQuery } from "./helpers";

vi.mock("next/navigation", () => ({ usePathname: () => "/review", useRouter: () => ({ push: vi.fn() }) }));
vi.mock("@/lib/api", async (orig) => ({ ...(await orig<typeof import("@/lib/api")>()), search: vi.fn(), stats: vi.fn() }));
import * as api from "@/lib/api";
import ReviewPage from "@/app/review/page";

const hit = (o: Partial<SearchHit>): SearchHit => ({ invoice_id: 5, document_id: 4, filename: "invoice.pdf", page_no: 1, snippet: "",
  score: 1, invoice_number: "INV-1001", supplier_name: "Acme Supplies Ltd", customer_name: null, total: "125.00", currency: "GBP",
  invoice_date: "2026-03-15", needs_review: true, top_issue: "subtotal 100.00 + tax 20.00 = 120.00, but total is 125.00", ...o });

beforeEach(() => vi.clearAllMocks());

describe("Needs review", () => {
  it("lists each invoice with its reason and opens it in queue mode", async () => {
    vi.mocked(api.search).mockResolvedValue([hit({}), hit({ invoice_id: 6, supplier_name: null, invoice_number: null, top_issue: null })]);
    vi.mocked(api.stats).mockResolvedValue({ documents: 2, invoices: 3, needs_review: 2, failed: 0, processing: 0 });
    renderWithQuery(<ReviewPage />);
    expect(await screen.findByText(/but total is 125.00/i)).toBeInTheDocument();
    expect(screen.getByText("Unknown supplier")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /INV-1001/ })).toHaveAttribute("href", "/invoices/5?queue=1");
    expect(api.search).toHaveBeenCalledWith(expect.objectContaining({ needs_review: true, sort: "newest" }));
    expect(await screen.findByText("2 invoices need review")).toBeInTheDocument();
  });

  it("empty queue says so and points to upload", async () => {
    vi.mocked(api.search).mockResolvedValue([]);
    vi.mocked(api.stats).mockResolvedValue({ documents: 2, invoices: 3, needs_review: 0, failed: 0, processing: 0 });
    renderWithQuery(<ReviewPage />);
    expect(await screen.findByText("Nothing needs review")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Upload documents" })).toHaveAttribute("href", "/");
  });
});
