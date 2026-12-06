/** Mirrors backend/app/api/schemas.py (decimals as strings, dates as ISO strings). */
export type DocStatus = "queued" | "processing" | "completed" | "needs_review" | "failed";
export type Stage = "queued" | "reading" | "extracting" | "checking" | "indexing" | "done" | "failed";
export type Severity = "error" | "warning";

export interface UploadResult { id: number | null; filename: string; status: string; error: string | null; duplicate_of: number | null }

export interface JobOut {
  id: number; stage: string; page_no: number | null; status: string; attempts: number; error: string | null;
  started_at: string | null; finished_at: string | null;
}
export interface FailedJob extends JobOut { document_id: number; filename: string }

export interface InvoiceSummary {
  id: number; page_start: number | null; page_end: number | null; sheet_name: string | null;
  invoice_number: string | null; invoice_date: string | null; supplier_name: string | null;
  total: string | null; currency: string | null; needs_review: boolean;
  issue_count: number; error_count: number; top_issue: string | null;
}

export interface DocumentOut {
  id: number; filename: string; file_type: string; size_bytes: number; page_count: number | null;
  status: DocStatus; error: string | null; error_code: string | null; created_at: string; updated_at: string;
  invoice_count: number;
}
export interface DocumentDetail extends DocumentOut { invoices: InvoiceSummary[]; jobs: JobOut[] }
export interface DocumentList { items: DocumentOut[]; total: number }

export interface StatusOut {
  status: DocStatus; stage: Stage; pages_total: number | null; pages_done: number; ocr_pages: number;
  sheet_count: number | null; invoices_total: number; invoices_done: number; error: string | null;
  error_code: string | null;
}

export interface PageOut { page_no: number; text: string; method: "text" | "ocr" | "sheet"; ocr_confidence: number | null }

export interface LineItem { position?: number; description: string | null; quantity: string | null; unit_price: string | null; amount: string | null }
export interface ValidationIssue {
  code: string; field: string | null; severity: Severity; message: string;
  related_invoice_id: number | null; related_document_id: number | null;
}
export interface Correction { field: string; old_value: string | null; new_value: string | null; corrected_by: string; created_at: string }

export interface InvoiceOut extends InvoiceSummary {
  document_id: number; filename: string; customer_name: string | null; subtotal: string | null; tax: string | null;
  field_confidence: Record<string, number>; line_items: LineItem[]; validation_errors: ValidationIssue[];
  corrections: Correction[];
}
export interface InvoicePatch { fields?: Record<string, string | null>; line_items?: LineItem[]; corrected_by: string }

export interface SearchHit {
  invoice_id: number | null; document_id: number; filename: string; page_no: number | null; snippet: string;
  score: number; invoice_number: string | null; supplier_name: string | null; customer_name: string | null;
  total: string | null; currency: string | null; invoice_date: string | null; needs_review: boolean | null;
  top_issue: string | null;
}
export type SearchMode = "keyword" | "semantic" | "hybrid";
export interface SearchParams {
  q?: string; mode?: SearchMode; supplier?: string; currency?: string; status?: string; needs_review?: boolean;
  date_from?: string; date_to?: string; min_total?: string; max_total?: string;
  sort?: "relevance" | "newest" | "date"; limit?: number; offset?: number;
}

export interface Stats { documents: number; invoices: number; needs_review: number; failed: number; processing: number }
export interface SheetTable { sheet: string; header: string[]; rows: string[][] }

export const FIELD_LABELS: Record<string, string> = {
  invoice_number: "Invoice number", invoice_date: "Invoice date", supplier_name: "Supplier",
  customer_name: "Customer", subtotal: "Subtotal", tax: "Tax", total: "Total", currency: "Currency",
};
export const FIELDS = Object.keys(FIELD_LABELS);
