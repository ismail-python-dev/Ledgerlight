import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { SearchHit } from "@/lib/types";
import { renderWithQuery } from "./helpers";

const replace = vi.fn();
vi.mock("next/navigation", () => ({ usePathname: () => "/search", useRouter: () => ({ replace, push: vi.fn() }),
  useSearchParams: () => new URLSearchParams() }));
vi.mock("@/lib/api", async (orig) => ({ ...(await orig<typeof import("@/lib/api")>()), search: vi.fn() }));
import * as api from "@/lib/api";
import SearchPage from "@/app/search/page";

const hit: SearchHit = { invoice_id: 5, document_id: 4, filename: "invoice.pdf", page_no: 1, snippet: "Invoice «INV-1001» from Acme",
  score: 0.9, invoice_number: "INV-1001", supplier_name: "Acme Supplies Ltd", customer_name: "Globex", total: "120.00", currency: "GBP",
  invoice_date: "2026-03-15", needs_review: false, top_issue: null };

beforeEach(() => { vi.clearAllMocks(); vi.mocked(api.search).mockResolvedValue([hit]); });
const box = () => screen.getByRole("searchbox", { name: /search invoices/i });

describe("Search", () => {
  it("explains search and sends nothing until there is a query", () => {
    renderWithQuery(<SearchPage />);
    expect(screen.getByText(/search every processed invoice/i)).toBeInTheDocument();
    expect(api.search).not.toHaveBeenCalled();
  });

  it("debounces typing into one request", async () => {
    renderWithQuery(<SearchPage />);
    for (const v of ["a", "ac", "acme"]) fireEvent.change(box(), { target: { value: v } });
    await waitFor(() => expect(api.search).toHaveBeenCalledTimes(1));
    expect(api.search).toHaveBeenCalledWith(expect.objectContaining({ q: "acme", mode: "hybrid" }));
  });

  it("mode switch changes the request mode", async () => {
    renderWithQuery(<SearchPage />);
    fireEvent.change(box(), { target: { value: "office chairs" } });
    await waitFor(() => expect(api.search).toHaveBeenCalled());
    fireEvent.click(screen.getByRole("button", { name: "Meaning" }));
    await waitFor(() => expect(api.search).toHaveBeenLastCalledWith(expect.objectContaining({ q: "office chairs", mode: "semantic" })));
    fireEvent.click(screen.getByRole("button", { name: "Exact words" }));
    await waitFor(() => expect(api.search).toHaveBeenLastCalledWith(expect.objectContaining({ mode: "keyword" })));
  });

  it("renders highlighted matches and links to the invoice", async () => {
    renderWithQuery(<SearchPage />);
    fireEvent.change(box(), { target: { value: "INV-1001" } });
    const link = await screen.findByRole("link", { name: /INV-1001/ });
    expect(link).toHaveAttribute("href", "/invoices/5");
    expect(within(link).getByText("INV-1001", { selector: "mark" })).toBeInTheDocument();
    expect(within(link).getByText("£120.00")).toBeInTheDocument();
  });

  it("filters become chips and can be removed", async () => {
    renderWithQuery(<SearchPage />);
    fireEvent.click(screen.getByRole("button", { name: "Add filter" }));
    fireEvent.change(screen.getByRole("textbox", { name: "Supplier contains" }), { target: { value: "acme" } });
    fireEvent.change(screen.getByRole("spinbutton", { name: "Total from" }), { target: { value: "100" } });
    fireEvent.change(screen.getByRole("spinbutton", { name: "Total to" }), { target: { value: "500" } });
    fireEvent.click(screen.getByRole("button", { name: "Apply filters" }));
    expect(screen.getByText("Supplier contains “acme”")).toBeInTheDocument();
    expect(screen.getByText("Total between 100 and 500")).toBeInTheDocument();
    await waitFor(() => expect(api.search).toHaveBeenLastCalledWith(
      expect.objectContaining({ supplier: "acme", min_total: "100", max_total: "500" })));
    fireEvent.click(screen.getByRole("button", { name: "Remove filter: Supplier contains “acme”" }));
    expect(screen.queryByText("Supplier contains “acme”")).toBeNull();
    await waitFor(() => expect(api.search).toHaveBeenLastCalledWith(expect.not.objectContaining({ supplier: "acme" })));
  });

  it("symbols-only query shows an explained empty state", async () => {
    vi.mocked(api.search).mockResolvedValue([]);
    renderWithQuery(<SearchPage />);
    fireEvent.change(box(), { target: { value: "%%%" } });
    expect(await screen.findByText("No invoices match “%%%”")).toBeInTheDocument();
    expect(screen.getByText(/try meaning search/i)).toBeInTheDocument();
  });
});
