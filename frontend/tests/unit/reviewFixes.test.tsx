import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useEffect } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import PageViewer from "@/components/source/PageViewer";
import PageRail from "@/components/source/PageRail";
import HistoryDrawer from "@/components/invoice/HistoryDrawer";
import { UploadQueueProvider, uploadHeadline, useUploadQueue } from "@/lib/uploadQueue";
import type { QItem } from "@/lib/uploadQueue";
import type { InvoiceOut } from "@/lib/types";
import { renderWithQuery } from "./helpers";

vi.mock("next/navigation", () => ({ useParams: () => ({ id: "11" }), usePathname: () => "/invoices/11",
  useRouter: () => ({ push: vi.fn() }), useSearchParams: () => new URLSearchParams() }));
vi.mock("@/lib/api", async (orig) => ({ ...(await orig<typeof import("@/lib/api")>()), patchInvoice: vi.fn() }));
import * as api from "@/lib/api";
import InvoiceReview from "@/components/invoice/InvoiceReview";

beforeEach(() => { vi.clearAllMocks(); localStorage.clear(); sessionStorage.clear(); });

describe("page images that fail to load", () => {
  it("viewer shows a plain error with a working retry instead of spinning", () => {
    render(<PageViewer docId={4} page={2} pageCount={3} onPage={() => {}} />);
    fireEvent.error(screen.getByAltText("Page 2 of 3"));
    expect(screen.getByRole("alert")).toHaveTextContent("This page couldn't be shown");
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(screen.queryByRole("alert")).toBeNull();
    expect(screen.getByAltText("Page 2 of 3").getAttribute("src")).toMatch(/pages\/2\/image\?width=1200&retry=1$/);
  });

  it("a failed thumbnail becomes a neutral placeholder", () => {
    const { container } = render(<PageRail docId={4} pageCount={2} current={1} onSelect={() => {}} />);
    fireEvent.error(container.querySelector("img")!);
    expect(screen.getByRole("button", { name: "Page 1" }).querySelector("img")).toBeNull();
  });
});

describe("upload queue lives above the pages", () => {
  function Adder({ files }: { files: File[] }) {
    const { add } = useUploadQueue();
    useEffect(() => { add(files); }, [add, files]);
    return null;
  }
  function Count() { return <p>items: {useUploadQueue().items.length}</p>; }

  it("keeps its items when the upload page unmounts (client navigation)", () => {
    vi.spyOn(XMLHttpRequest.prototype, "open").mockImplementation(() => {});
    vi.spyOn(XMLHttpRequest.prototype, "send").mockImplementation(() => {});
    const files = [new File(["x"], "a.pdf")];
    const { rerender } = render(<UploadQueueProvider><Adder files={files} /></UploadQueueProvider>);
    rerender(<UploadQueueProvider><p>documents page</p></UploadQueueProvider>);
    rerender(<UploadQueueProvider><Count /></UploadQueueProvider>);
    expect(screen.getByText("items: 1")).toBeInTheDocument();
  });

  it("only promises the user can leave once every file has been sent", () => {
    const item = (state: QItem["state"]): QItem => ({ key: state, name: "a", size: 1, state, progress: 0 });
    expect(uploadHeadline([item("sending"), item("sent")]).sub).toBe("Keep this tab open until the uploads finish. You can use the rest of Ledgerlight meanwhile.");
    expect(uploadHeadline([item("sent"), item("rejected")]).sub).toBe("You can leave this page; processing continues in the background.");
  });
});

const invoice = {
  id: 11, document_id: 3, filename: "a.pdf", page_start: 1, page_end: 1, sheet_name: null, invoice_number: "INV-1001",
  invoice_date: "2026-03-15", supplier_name: "Acme", customer_name: "Globex", subtotal: "100.00", tax: "20.00", total: "125.00",
  currency: "GBP", needs_review: true, issue_count: 0, error_count: 0, top_issue: null, field_confidence: {}, line_items: [],
  corrections: [], validation_errors: [],
} as InvoiceOut;

describe("keyboard focus in dialogs", () => {
  it("name dialog keeps focus inside, Esc cancels quietly and focus returns to the field", async () => {
    const user = userEvent.setup();
    renderWithQuery(<InvoiceReview invoice={invoice} pageCount={0} fileType="pdf" />);
    await user.click(screen.getByRole("button", { name: /^total/i }));
    await user.clear(screen.getByRole("textbox", { name: "Total" }));
    await user.type(screen.getByRole("textbox", { name: "Total" }), "120{Enter}");
    const dialog = await screen.findByRole("dialog");
    for (let i = 0; i < 6; i++) await user.tab();
    expect(dialog).toContainElement(document.activeElement as HTMLElement);
    await user.keyboard("{Escape}");
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(screen.queryByRole("alert")).toBeNull(); // a deliberate cancel is not an error
    expect(api.patchInvoice).not.toHaveBeenCalled();
    expect(document.activeElement).toHaveAccessibleName(/^Total/);
  });

  it("history drawer takes focus, closes on Esc and gives focus back", async () => {
    const onClose = vi.fn();
    const opener = document.createElement("button");
    document.body.appendChild(opener);
    opener.focus();
    const { rerender } = render(<HistoryDrawer open corrections={[]} onClose={onClose} />);
    await waitFor(() => expect(document.activeElement).toHaveAccessibleName("Close history"));
    fireEvent.keyDown(document.activeElement!, { key: "Escape" });
    expect(onClose).toHaveBeenCalled();
    await act(async () => { rerender(<HistoryDrawer open={false} corrections={[]} onClose={onClose} />); });
    await waitFor(() => expect(document.activeElement).toBe(opener));
  });
});
