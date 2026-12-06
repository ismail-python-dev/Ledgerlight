"""Processing pipeline. Each function does one stage against the database and is called by a
Celery task (app/tasks.py). Kept free of Celery so it can be tested and reasoned about directly.

  upload -> create_document -> [ingest_page x N | ingest_nonpdf] -> finalize
                                                           (segment, extract, validate, index)
"""
from __future__ import annotations

import hashlib
import logging
from contextlib import contextmanager
from datetime import datetime, timezone
from functools import lru_cache

from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from . import storage
from .config import get_settings
from .extract.llm import LLMClient, extract_invoice
from .extract.schema import FIELDS, InvoiceFields
from .extract.segment import segment_pages
from .extract.sheet_mapper import extract_table
from .ingest import image as image_ingest
from .ingest import pdf as pdf_ingest
from .ingest.detect import detect_type
from .ingest.sheet import parse_spreadsheet, table_to_text
from .ingest.types import CONTENT_TYPES, CorruptFileError, FileType, PageText
from .models import (DocStatus, Document, Invoice, JobStage, JobStatus, LineItem, Page, ProcessingJob,
                     ValidationError)
from .search.query import index_document
from .validate.cross import check_cross_document, matching_invoices
from .validate.rules import needs_review, validate_invoice

log = logging.getLogger(__name__)
CROSS_CODES = ("DUPLICATE_INVOICE", "CROSS_DOC_MISMATCH")


def make_llm_client() -> LLMClient:
    return LLMClient()


def _now() -> datetime:
    return datetime.now(timezone.utc)


# --------------------------------------------------------------------------- upload
def create_document(session: Session, filename: str, data: bytes) -> tuple[Document, bool]:
    """Store a new upload. Returns (document, created). Identical bytes return the existing document.

    Raises UnsupportedFileError for types we do not accept. A file whose content is unreadable or does
    not match its extension is stored as a `failed` document so the user sees why.
    """
    sha = hashlib.sha256(data).hexdigest()
    existing = session.scalar(select(Document).where(Document.sha256 == sha))
    if existing:
        return existing, False
    error, ftype = None, None
    try:
        ftype = detect_type(data, filename)
    except CorruptFileError as e:
        error = str(e)
    key = storage.original_key(sha)
    storage.put_bytes(key, data, CONTENT_TYPES.get(ftype, "application/octet-stream"))
    doc = Document(filename=filename[:512], file_type=ftype.value if ftype else filename.rsplit(".", 1)[-1][:8].lower(),
                   sha256=sha, size_bytes=len(data), storage_key=key,
                   status=DocStatus.failed.value if error else DocStatus.queued.value, error=error)
    session.add(doc)
    try:
        session.commit()
    except IntegrityError:  # the same file uploaded concurrently: the other request won
        session.rollback()
        return session.scalar(select(Document).where(Document.sha256 == sha)), False
    return doc, True


# --------------------------------------------------------------------------- jobs
@contextmanager
def job(session: Session, document_id: int, stage: JobStage, page_no: int | None = None):
    """Track one stage run in processing_jobs. Retries reuse the row and bump `attempts`."""
    row = session.scalar(select(ProcessingJob).where(
        ProcessingJob.document_id == document_id, ProcessingJob.stage == stage.value,
        ProcessingJob.page_no.is_(None) if page_no is None else ProcessingJob.page_no == page_no,
        ProcessingJob.status.in_([JobStatus.queued.value, JobStatus.running.value, JobStatus.failed.value])))
    if row is None:
        row = ProcessingJob(document_id=document_id, stage=stage.value, page_no=page_no, attempts=0)
        session.add(row)
    row.status, row.attempts, row.started_at, row.error = JobStatus.running.value, row.attempts + 1, _now(), None
    session.commit()
    job_id = row.id
    try:
        yield row
    except Exception as e:
        session.rollback()
        row = session.get(ProcessingJob, job_id)
        row.status, row.error, row.finished_at = JobStatus.failed.value, f"{type(e).__name__}: {e}"[:1000], _now()
        session.commit()
        raise
    row.status = JobStatus.failed.value if row.error else JobStatus.succeeded.value  # soft failure keeps going
    row.finished_at = _now()
    session.commit()


def mark_job_dead(session: Session, document_id: int, stage: JobStage, page_no: int | None = None) -> None:
    row = session.scalar(select(ProcessingJob).where(
        ProcessingJob.document_id == document_id, ProcessingJob.stage == stage.value,
        ProcessingJob.page_no.is_(None) if page_no is None else ProcessingJob.page_no == page_no)
        .order_by(ProcessingJob.id.desc()))
    if row is not None:
        row.status = JobStatus.dead.value
        session.commit()


def fail_document(session: Session, document_id: int, err: Exception | str) -> None:
    session.rollback()
    doc = session.get(Document, document_id)
    doc.status, doc.error = DocStatus.failed.value, str(err)[:500]
    session.commit()
    log.warning("document %s failed: %s", document_id, doc.error)


# --------------------------------------------------------------------------- ingest
@lru_cache(maxsize=2)
def _original(storage_key: str) -> bytes:
    """Per-process cache: the N page jobs of one PDF download it once, not N times."""
    return storage.get_bytes(storage_key)


def start(session: Session, document_id: int) -> int | None:
    """Mark processing; for PDFs return the page count (validated against MAX_PAGES)."""
    doc = session.get(Document, document_id)
    doc.status, doc.error = DocStatus.processing.value, None
    session.commit()
    if doc.file_type != FileType.PDF.value:
        return None
    n = pdf_ingest.page_count(_original(doc.storage_key))
    limit = get_settings().max_pages
    if n > limit:
        raise CorruptFileError(f"too many pages ({n} > {limit})")
    doc.page_count = n
    session.commit()
    return n


def _save_page(session: Session, document_id: int, page: PageText, image_key: str | None = None) -> None:
    session.execute(delete(Page).where(Page.document_id == document_id, Page.page_no == page.page_no))
    session.add(Page(document_id=document_id, page_no=page.page_no, text=page.text, method=page.method,
                     ocr_confidence=page.ocr_confidence, image_key=image_key))


def ingest_page(session: Session, document_id: int, page_no: int) -> None:
    with job(session, document_id, JobStage.page, page_no) as row:
        doc = session.get(Document, document_id)
        try:
            page, png = pdf_ingest.extract_page(_original(doc.storage_key), page_no)
        except CorruptFileError as e:
            # one damaged page must not sink a 1000-page document: keep it empty and flag the job
            page, png, row.error = PageText(page_no, "", "text"), None, str(e)
        key = None
        if png is not None:
            key = storage.page_image_key(doc.sha256, page_no)
            storage.put_bytes(key, png, "image/png")
        _save_page(session, document_id, page, key)


def ingest_nonpdf(session: Session, document_id: int) -> None:
    with job(session, document_id, JobStage.ingest):
        doc = session.get(Document, document_id)
        data, ftype = _original(doc.storage_key), FileType(doc.file_type)
        if ftype.is_image:
            pages = image_ingest.extract_image(data)
        else:
            pages = [PageText(n, table_to_text(t), "sheet")
                     for n, t in enumerate(parse_spreadsheet(data, ftype), start=1)]
        for p in pages:
            _save_page(session, document_id, p)
        doc.page_count = len(pages)


# --------------------------------------------------------------------------- validation
def to_fields(inv: Invoice) -> InvoiceFields:
    return InvoiceFields(
        **{f: getattr(inv, f) for f in FIELDS},
        line_items=[{"description": li.description, "quantity": li.quantity, "unit_price": li.unit_price,
                     "amount": li.amount} for li in inv.line_items],
        field_confidence=inv.field_confidence or {})


def revalidate(session: Session, inv: Invoice) -> None:
    """Re-run all rules for one invoice and replace its stored validation errors."""
    fields = to_fields(inv)
    issues = validate_invoice(fields) + check_cross_document(session, inv)
    session.execute(delete(ValidationError).where(ValidationError.invoice_id == inv.id))
    session.add_all(ValidationError(invoice_id=inv.id, code=i.code, field=i.field, severity=i.severity,
                                    message=i.message) for i in issues)
    inv.needs_review = needs_review(issues, fields)
    session.flush()


def refresh_document_status(session: Session, document_id: int) -> None:
    doc = session.get(Document, document_id)
    if doc.status in (DocStatus.failed.value, DocStatus.queued.value, DocStatus.processing.value):
        return
    invs = session.scalars(select(Invoice).where(Invoice.document_id == document_id)).all()
    doc.status = (DocStatus.needs_review.value if not invs or any(i.needs_review for i in invs)
                  else DocStatus.completed.value)


def validate_and_link(session: Session, invoices: list[Invoice]) -> None:
    """Validate new/changed invoices, then re-check the invoices they duplicate or contradict
    in other documents, so both sides of a cross-document mismatch are flagged."""
    touched_docs = set()
    for inv in invoices:
        revalidate(session, inv)
        for other in matching_invoices(session, inv):
            revalidate(session, other)
            touched_docs.add(other.document_id)
    for doc_id in touched_docs:
        refresh_document_status(session, doc_id)


# --------------------------------------------------------------------------- finalize
def _extract(session: Session, doc: Document, client: LLMClient) -> list[tuple[InvoiceFields, dict]]:
    """Returns (fields, placement) per invoice; placement has page_start/page_end/sheet_name."""
    ftype = FileType(doc.file_type)
    if ftype.is_sheet:
        out = []
        for n, table in enumerate(parse_spreadsheet(_original(doc.storage_key), ftype), start=1):
            for fields in extract_table(table, client):
                out.append((fields, {"page_start": n, "page_end": n, "sheet_name": table.sheet}))
        return out
    pages = session.scalars(select(Page).where(Page.document_id == doc.id).order_by(Page.page_no)).all()
    by_no = {p.page_no: p for p in pages}
    out = []
    for start_no, end_no in segment_pages([PageText(p.page_no, p.text, p.method) for p in pages]):
        text = "\n\n".join(f"--- page {n} ---\n{by_no[n].text}" for n in range(start_no, end_no + 1) if n in by_no)
        if not text.strip():
            continue
        out.append((extract_invoice(text, client), {"page_start": start_no, "page_end": end_no}))
    return out


def finalize(session: Session, document_id: int, client: LLMClient | None = None) -> None:
    with job(session, document_id, JobStage.finalize):
        doc = session.get(Document, document_id)
        if doc.status == DocStatus.failed.value:
            return
        extracted = _extract(session, doc, client or make_llm_client())
        session.execute(delete(Invoice).where(Invoice.document_id == document_id))
        new = []
        for fields, placement in extracted:
            inv = Invoice(document_id=document_id, **placement, **{f: getattr(fields, f) for f in FIELDS},
                          raw_extraction=fields.model_dump(mode="json"), field_confidence=fields.field_confidence)
            inv.line_items = [LineItem(position=n, description=li.description, quantity=li.quantity,
                                       unit_price=li.unit_price, amount=li.amount)
                              for n, li in enumerate(fields.line_items)]
            session.add(inv)
            new.append(inv)
        session.flush()
        validate_and_link(session, new)
        index_document(session, document_id)
        doc.error = None if new else "no invoice found"
        doc.status = DocStatus.completed.value  # refresh_document_status decides the final value
        refresh_document_status(session, document_id)


# --------------------------------------------------------------------------- reprocess
def reprocess(session: Session, document_id: int) -> None:
    """Run the whole pipeline again (e.g. after a failure or a fixed LLM outage).
    Job history is kept; pages and invoices are rebuilt."""
    from .tasks import process_document
    doc = session.get(Document, document_id)
    session.execute(delete(Page).where(Page.document_id == document_id))
    session.execute(delete(Invoice).where(Invoice.document_id == document_id))
    doc.status, doc.error = DocStatus.queued.value, None
    session.commit()
    process_document.delay(document_id)
