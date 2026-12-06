import { act, fireEvent, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import FieldRow from "@/components/invoice/FieldRow";
import IssuesBar from "@/components/invoice/IssuesBar";
import LineItems from "@/components/invoice/LineItems";
import { ApiError } from "@/lib/api";
import type { InvoiceOut, ValidationIssue } from "@/lib/types";
import { renderWithQuery } from "./helpers";

vi.mock("next/navigation", () => ({ useParams: () => ({ id: "11" }), usePathname: () => "/invoices/11",
  useRouter: () => ({ push: vi.fn() }), useSearchParams: () => new URLSearchParams() }));
vi.mock("@/lib/api", async (orig) => ({ ...(await orig<typeof import("@/lib/api")>()), patchInvoice: vi.fn(), getInvoice: vi.fn(),
  search: vi.fn() }));
import * as api from "@/lib/api";
import InvoiceReview from "@/components/invoice/InvoiceReview";

beforeEach(() => { vi.clearAllMocks(); localStorage.clear(); });

describe("FieldRow", () => {
  const setup = (onSave = vi.fn().mockResolvedValue(undefined)) => {
    renderWithQuery(<FieldRow name="total" label="Total" value="120.00" confidence={0.82} onSave={onSave} />);
    return onSave;
  };

  it("saves on enter", async () => {
    const onSave = setup();
    fireEvent.click(screen.getByRole("button", { name: /total/i }));
    const input = screen.getByRole("textbox", { name: "Total" });
    fireEvent.change(input, { target: { value: "125" } });
    fireEvent.keyDown(input, { key: "Enter" });
    await waitFor(() => expect(onSave).toHaveBeenCalledWith("125"));
    expect(screen.getByLabelText("Confidence 82%")).toBeInTheDocument();
  });

  it("escape cancels", () => {
    const onSave = setup();
    fireEvent.click(screen.getByRole("button", { name: /total/i }));
    fireEvent.keyDown(screen.getByRole("textbox", { name: "Total" }), { key: "Escape" });
    expect(screen.queryByRole("textbox")).toBeNull();
    expect(onSave).not.toHaveBeenCalled();
  });

  it("422 shows the message and keeps the typed value", async () => {
    setup(vi.fn().mockRejectedValue(new ApiError(422, "could not parse value for: ['total']")));
    fireEvent.click(screen.getByRole("button", { name: /total/i }));
    const input = screen.getByRole("textbox", { name: "Total" });
    fireEvent.change(input, { target: { value: "abc" } });
    fireEvent.keyDown(input, { key: "Enter" });
    expect(await screen.findByText(/could not parse/)).toBeInTheDocument();
    expect(screen.getByRole("textbox", { name: "Total" })).toHaveValue("abc");
  });

  it("empty value is shown as not found", () => {
    renderWithQuery(<FieldRow name="tax" label="Tax" value={null} confidence={0} onSave={vi.fn()} />);
    expect(screen.getByText("Not found")).toBeInTheDocument();
  });
});

const issue = (o: Partial<ValidationIssue>): ValidationIssue => ({ code: "MISSING_FIELD", field: "tax", severity: "warning",
  message: "Tax is missing", related_invoice_id: null, related_document_id: null, ...o });

describe("IssuesBar", () => {
  it("orders errors first and focuses the field on click", () => {
    const onFocus = vi.fn();
    renderWithQuery(<IssuesBar onFocusField={onFocus} issues={[issue({}), issue({ code: "TOTAL_MISMATCH", field: "total",
      severity: "error", message: "subtotal 100.00 + tax 20.00 = 120.00, but total is 125.00" })]} />);
    const items = screen.getAllByRole("listitem");
    expect(items[0]).toHaveTextContent("but total is 125.00");
    fireEvent.click(within(items[0]).getByRole("button"));
    expect(onFocus).toHaveBeenCalledWith("total");
  });

  it("links to the related invoice and says when everything passed", () => {
    const { rerender } = renderWithQuery(<IssuesBar onFocusField={vi.fn()} issues={[issue({ code: "CROSS_DOC_MISMATCH",
      severity: "error", field: "total", message: "same invoice as 7 but values differ", related_invoice_id: 7 })]} />);
    expect(screen.getByRole("link", { name: /open the other invoice/i })).toHaveAttribute("href", "/invoices/7");
    rerender(<IssuesBar onFocusField={vi.fn()} issues={[]} />);
    expect(screen.getByText("All checks passed")).toBeInTheDocument();
  });
});

describe("LineItems", () => {
  it("compares the line sum with the subtotal", () => {
    const items = [{ description: "Widget", quantity: "2", unit_price: "30.0000", amount: "60.00" },
                   { description: "Gadget", quantity: "1", unit_price: "40.0000", amount: "40.00" }];
    const { rerender } = renderWithQuery(<LineItems items={items} subtotal="100.00" total="120.00" currency="GBP" onSave={vi.fn()} />);
    expect(screen.getByText("Lines add up to £100.00, matching the subtotal")).toBeInTheDocument();
    rerender(<LineItems items={items} subtotal="110.00" total="132.00" currency="GBP" onSave={vi.fn()} />);
    expect(screen.getByText("Lines add up to £100.00, but the subtotal is £110.00")).toBeInTheDocument();
  });

  it("edits, adds and removes rows then saves", async () => {
    const onSave = vi.fn().mockResolvedValue(undefined);
    renderWithQuery(<LineItems items={[{ description: "Widget", quantity: "2", unit_price: "30", amount: "60" }]} subtotal="60" total="72"
                               currency="GBP" onSave={onSave} />);
    fireEvent.click(screen.getByRole("button", { name: "Edit line items" }));
    fireEvent.click(screen.getByRole("button", { name: "Add a line" }));
    fireEvent.change(screen.getAllByRole("textbox", { name: "Description" })[1], { target: { value: "Gadget" } });
    fireEvent.change(screen.getAllByRole("textbox", { name: "Amount" })[1], { target: { value: "10" } });
    fireEvent.click(screen.getAllByRole("button", { name: "Remove line" })[0]);
    fireEvent.click(screen.getByRole("button", { name: "Save line items" }));
    await waitFor(() => expect(onSave).toHaveBeenCalledWith([{ description: "Gadget", quantity: null, unit_price: null, amount: "10" }]));
  });
});

const invoice: InvoiceOut = {
  id: 11, document_id: 3, filename: "a.pdf", page_start: 1, page_end: 1, sheet_name: null, invoice_number: "INV-1001",
  invoice_date: "2026-03-15", supplier_name: "Acme Supplies Ltd", customer_name: "Globex Corp", subtotal: "100.00", tax: "20.00",
  total: "125.00", currency: "GBP", needs_review: true, issue_count: 1, error_count: 1, top_issue: "x",
  field_confidence: { total: 0.9 }, line_items: [], corrections: [],
  validation_errors: [issue({ code: "TOTAL_MISMATCH", field: "total", severity: "error", message: "subtotal 100.00 + tax 20.00 = 120.00, but total is 125.00" })],
};

describe("InvoiceReview", () => {
  it("asks for a name before the first save, then saves and shows the result", async () => {
    vi.mocked(api.patchInvoice).mockResolvedValue({ ...invoice, total: "120.00", needs_review: false, validation_errors: [],
      corrections: [{ field: "total", old_value: "125.00", new_value: "120.00", corrected_by: "Ismail", created_at: "2026-12-06T10:00:00Z" }] });
    renderWithQuery(<InvoiceReview invoice={invoice} pageCount={1} fileType="pdf" />);
    fireEvent.click(screen.getByRole("button", { name: /^total/i }));
    const input = screen.getByRole("textbox", { name: "Total" });
    fireEvent.change(input, { target: { value: "120" } });
    fireEvent.keyDown(input, { key: "Enter" });
    const name = await screen.findByRole("textbox", { name: "Your name" });
    expect(api.patchInvoice).not.toHaveBeenCalled();
    fireEvent.change(name, { target: { value: "Ismail" } });
    await act(async () => { fireEvent.click(screen.getByRole("button", { name: "Save and continue" })); });
    await waitFor(() => expect(api.patchInvoice).toHaveBeenCalledWith(11, { fields: { total: "120" }, corrected_by: "Ismail" }));
    expect(await screen.findByText("All checks passed")).toBeInTheDocument();
    expect(localStorage.getItem("ledgerlight.name")).toBe("Ismail");
  });
});

describe("IssuesBar grouping", () => {
  it("collapses many issues of the same kind and expands on request", () => {
    const many = Array.from({ length: 6 }, (_, n) => issue({ code: "CROSS_DOC_MISMATCH", severity: "error", field: "total",
      message: `The copy in file${n}.csv differs: total 1.00 there, 2.00 here`, related_invoice_id: 100 + n }));
    renderWithQuery(<IssuesBar onFocusField={vi.fn()} issues={[issue({}), ...many]} />);
    expect(screen.getAllByText(/^The copy in file/)).toHaveLength(2);
    fireEvent.click(screen.getByRole("button", { name: "Show 4 more like this" }));
    expect(screen.getAllByText(/^The copy in file/)).toHaveLength(6);
    expect(screen.getByText("Tax is missing")).toBeInTheDocument();
  });
});
