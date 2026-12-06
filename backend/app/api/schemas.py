from datetime import date, datetime
from decimal import Decimal
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class Orm(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class UploadResult(BaseModel):
    id: int | None
    filename: str
    status: str
    error: str | None = None
    duplicate_of: int | None = None


class JobOut(Orm):
    id: int
    stage: str
    page_no: int | None
    status: str
    attempts: int
    error: str | None
    started_at: datetime | None
    finished_at: datetime | None


class FailedJobOut(JobOut):
    document_id: int
    filename: str


class InvoiceSummary(Orm):
    id: int
    page_start: int | None
    page_end: int | None
    sheet_name: str | None
    invoice_number: str | None
    invoice_date: date | None
    supplier_name: str | None
    total: Decimal | None
    currency: str | None
    needs_review: bool
    issue_count: int = 0
    error_count: int = 0
    top_issue: str | None = None


class DocumentOut(Orm):
    id: int
    filename: str
    file_type: str
    size_bytes: int
    page_count: int | None
    status: str
    error: str | None
    error_code: str | None = None
    created_at: datetime
    updated_at: datetime
    invoice_count: int = 0


class DocumentDetail(DocumentOut):
    invoices: list[InvoiceSummary]
    jobs: list[JobOut]


class DocumentList(BaseModel):
    items: list[DocumentOut]
    total: int


class StatusOut(BaseModel):
    status: str
    stage: str  # queued | reading | extracting | checking | indexing | done | failed
    pages_total: int | None
    pages_done: int
    ocr_pages: int = 0
    sheet_count: int | None = None
    invoices_total: int = 0
    invoices_done: int = 0
    error: str | None
    error_code: str | None = None


class PageOut(Orm):
    page_no: int
    text: str
    method: str
    ocr_confidence: float | None


class LineItemOut(Orm):
    position: int
    description: str | None
    quantity: Decimal | None
    unit_price: Decimal | None
    amount: Decimal | None


class ValidationErrorOut(Orm):
    code: str
    field: str | None
    severity: str
    message: str
    related_invoice_id: int | None = None
    related_document_id: int | None = None


class StatsOut(BaseModel):
    documents: int
    invoices: int
    needs_review: int
    failed: int
    processing: int


class CorrectionOut(Orm):
    field: str
    old_value: str | None
    new_value: str | None
    corrected_by: str
    created_at: datetime


class InvoiceOut(InvoiceSummary):
    document_id: int
    filename: str
    customer_name: str | None
    subtotal: Decimal | None
    tax: Decimal | None
    field_confidence: dict[str, float]
    line_items: list[LineItemOut]
    validation_errors: list[ValidationErrorOut]
    corrections: list[CorrectionOut]


class InvoicePatch(BaseModel):
    fields: dict[str, Any] = Field(default_factory=dict)
    line_items: list[dict[str, Any]] | None = None
    corrected_by: str = Field(min_length=1, max_length=128)


class SheetTableOut(BaseModel):
    sheet: str
    header: list[str]
    rows: list[list[str]]
