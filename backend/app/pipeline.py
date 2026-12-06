"""Processing pipeline. Each function is one short, restartable stage called by a Celery task
(app/tasks.py); none of them knows about Celery.

  upload -> create_document
         -> ingest              (PDF: page count; images/spreadsheets: all pages)
         -> ingest_page x N     (PDF only, in parallel)
         -> plan_segments       (one segment per invoice / table)
         -> extract_segment x M (one LLM call each, committed on its own: a retry redoes one invoice)
         -> link                (validation + duplicate / cross-document checks, serialized by a lock)
         -> index               (embeddings for semantic search)
"""
from __future__ import annotations

import hashlib
import logging
from contextlib import contextmanager
from datetime import datetime, timezone
from functools import lru_cache

from sqlalchemy import delete, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from . import storage
from .config import get_settings
from .extract.llm import MAX_CHARS, LLMClient, extract_invoice
from .extract.schema import FIELDS, InvoiceFields
from .extract.segment import segment_pages
from .extract.sheet_mapper import extract_table
from .ingest import image as image_ingest
from .ingest import pdf as pdf_ingest
from .ingest.detect import detect_type
from .ingest.render import render_page
from .ingest.sheet import parse_spreadsheet, table_to_text
from .ingest.types import CONTENT_TYPES, CorruptFileError, FileType, PageText
from .models import (Chunk, DocStatus, Document, Invoice, JobStage, JobStatus, LineItem, Page, ProcessingJob,
                     ValidationError)
from .search.query import index_document
from .validate.cross import check_cross_document, matching_invoices
from .validate.rules import Issue, needs_review, validate_invoice

log = logging.getLogger(__name__)
MAX_JOB_ATTEMPTS = 6      # above Celery's own retries: only reached when a worker keeps dying on this job
LONG_SEGMENT_PAGES = 25   # one "invoice" this long usually means segmentation missed boundaries
LINK_LOCK = 0x1A7E_0001   # pg advisory lock: cross-document linking runs one document at a time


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
    error, code, ftype = None, None, None
    try:  # first: a name we do not accept is refused even if the same bytes came in before under another name
        ftype = detect_type(data, filename)
    except CorruptFileError as e:
        error, code = str(e), error_code_for(e)
    sha = hashlib.sha256(data).hexdigest()
    existing = session.scalar(select(Document).where(Document.sha256 == sha))
    if existing:
        return existing, False
    key = storage.original_key(sha)
    storage.put_bytes(key, data, CONTENT_TYPES.get(ftype, "application/octet-stream"))
    doc = Document(filename=filename[:512], file_type=ftype.value if ftype else filename.rsplit(".", 1)[-1][:8].lower(),
                   sha256=sha, size_bytes=len(data), storage_key=key,
                   status=DocStatus.failed.value if error else DocStatus.queued.value, error=error, error_code=code)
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
    elif row.attempts >= MAX_JOB_ATTEMPTS:  # poison message: redelivered after crashes/timeouts
        row.status, row.error = JobStatus.dead.value, "gave up: worker crashed or timed out repeatedly"
        session.commit()
        raise CorruptFileError(f"gave up after {row.attempts} attempts of {stage.value} "
                               "(worker crashed or timed out repeatedly)")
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


ERROR_CODES = (  # message fragment -> stable code shown by the UI as a plain sentence
    ("encrypted pdf", "encrypted"), ("empty file", "empty"), ("content does not match extension", "type_mismatch"),
    ("too many pages", "too_many_pages"), ("unreadable image", "unreadable_image"),
    ("unreadable spreadsheet", "unreadable_spreadsheet"), ("could not queue", "queue_unavailable"),
    ("gave up", "gave_up"), ("failed after retries", "gave_up"), ("internal error", "internal"),
)


def error_code_for(err: Exception | str) -> str:
    text_ = str(err).lower()
    for fragment, code in ERROR_CODES:
        if fragment in text_:
            return code
    return "corrupt" if isinstance(err, CorruptFileError) else "internal"


def fail_document(session: Session, document_id: int, err: Exception | str) -> None:
    session.rollback()
    doc = session.get(Document, document_id)
    doc.status, doc.error, doc.error_code = DocStatus.failed.value, str(err)[:500], error_code_for(err)
    session.commit()
    log.warning("document %s failed: %s", document_id, doc.error)


# --------------------------------------------------------------------------- ingest
@lru_cache(maxsize=2)
def _original(storage_key: str) -> bytes:
    """Per-process cache: the N page jobs of one PDF download it once, not N times."""
    return storage.get_bytes(storage_key)


def _thumbnail(doc: Document, data: bytes, ftype: FileType, page_no: int) -> None:
    """Pre-render the 200 px thumbnail the web app shows, while the file is already in memory.
    Best effort: a failed thumbnail never fails the page (the API renders it on demand instead)."""
    try:
        png = render_page(data, ftype, page_no, storage.THUMB_WIDTH)
        storage.put_bytes(storage.render_key(doc.sha256, page_no, storage.THUMB_WIDTH), png, "image/png")
    except Exception as e:  # noqa: BLE001
        log.info("thumbnail for doc %s page %s skipped: %s", doc.id, page_no, e)


def _save_page(session: Session, document_id: int, page: PageText, image_key: str | None = None) -> None:
    session.execute(delete(Page).where(Page.document_id == document_id, Page.page_no == page.page_no))
    session.add(Page(document_id=document_id, page_no=page.page_no, text=page.text, method=page.method,
                     ocr_confidence=page.ocr_confidence, image_key=image_key))


def ingest(session: Session, document_id: int) -> int | None:
    """Mark processing. PDF: validate and return the page count (pages are ingested by page jobs).
    Images and spreadsheets: ingest every page here and return None."""
    with job(session, document_id, JobStage.ingest):
        doc = session.get(Document, document_id)
        doc.status, doc.error, doc.error_code = DocStatus.processing.value, None, None
        session.commit()
        data, ftype = _original(doc.storage_key), FileType(doc.file_type)
        if ftype == FileType.PDF:
            n = pdf_ingest.page_count(data)
            limit = get_settings().max_pages
            if n > limit:
                raise CorruptFileError(f"too many pages ({n} > {limit})")
            doc.page_count = n
            return n
        if ftype.is_image:
            pages = image_ingest.extract_image(data)
            for p in pages:
                _thumbnail(doc, data, ftype, p.page_no)
        else:
            pages = [PageText(n, table_to_text(t), "sheet")
                     for n, t in enumerate(parse_spreadsheet(data, ftype), start=1)]
        for p in pages:
            _save_page(session, document_id, p)
        doc.page_count = len(pages)
        return None


def ingest_page(session: Session, document_id: int, page_no: int) -> None:
    with job(session, document_id, JobStage.page, page_no) as row:
        doc = session.get(Document, document_id)
        data = _original(doc.storage_key)
        try:
            page, png = pdf_ingest.extract_page(data, page_no)
        except CorruptFileError as e:
            # one damaged page must not sink a 1000-page document: keep it empty and flag the job
            page, png, row.error = PageText(page_no, "", "text"), None, str(e)
        key = None
        if png is not None:
            key = storage.page_image_key(doc.sha256, page_no)
            storage.put_bytes(key, png, "image/png")
        _save_page(session, document_id, page, key)
        _thumbnail(doc, data, FileType.PDF, page_no)


# --------------------------------------------------------------------------- extraction
def segment_key(seg: dict) -> int:
    return seg["start"] if seg["kind"] == "pages" else seg["index"]


def _placement(seg: dict) -> dict:
    if seg["kind"] == "pages":
        return {"page_start": seg["start"], "page_end": seg["end"]}
    return {"page_start": seg["index"], "page_end": seg["index"]}


def plan_segments(session: Session, document_id: int) -> list[dict]:
    """Decide the extraction units: one per invoice in a PDF/image, one per spreadsheet table.
    Starts a fresh run: invoices from any earlier run are removed."""
    with job(session, document_id, JobStage.extract):
        doc = session.get(Document, document_id)
        if doc.status == DocStatus.failed.value:
            return []
        session.execute(delete(Invoice).where(Invoice.document_id == document_id))
        pages = session.scalars(select(Page).where(Page.document_id == document_id).order_by(Page.page_no)).all()
        if FileType(doc.file_type).is_sheet:
            return [{"kind": "table", "index": p.page_no} for p in pages]
        nonempty = {p.page_no for p in pages if p.text.strip()}
        return [{"kind": "pages", "start": a, "end": b}
                for a, b in segment_pages([PageText(p.page_no, p.text, p.method) for p in pages])
                if any(n in nonempty for n in range(a, b + 1))]


def _store(session: Session, document_id: int, seg: dict, results: list[tuple[InvoiceFields, dict, dict]]) -> None:
    """Replace this segment's invoices (idempotent across retries)."""
    pl = _placement(seg)
    session.execute(delete(Invoice).where(Invoice.document_id == document_id,
                                          Invoice.page_start == pl["page_start"], Invoice.page_end == pl["page_end"]))
    for fields, extra, meta in results:
        raw = fields.model_dump(mode="json") if fields is not None else {}
        raw["_meta"] = meta
        inv = Invoice(document_id=document_id, **pl, **extra, raw_extraction=raw,
                      field_confidence=fields.field_confidence if fields is not None else {},
                      **({f: getattr(fields, f) for f in FIELDS} if fields is not None else {}))
        if fields is not None:
            inv.line_items = [LineItem(position=n, description=li.description, quantity=li.quantity,
                                       unit_price=li.unit_price, amount=li.amount)
                              for n, li in enumerate(fields.line_items)]
        session.add(inv)


def extract_segment(session: Session, document_id: int, seg: dict, client: LLMClient | None = None) -> None:
    with job(session, document_id, JobStage.extract, segment_key(seg)):
        doc = session.get(Document, document_id)
        if doc.status == DocStatus.failed.value:
            return
        ftype = FileType(doc.file_type)
        if seg["kind"] == "table":
            table = parse_spreadsheet(_original(doc.storage_key), ftype)[seg["index"] - 1]
            session.commit()  # no transaction stays open during a possible LLM call
            results = [(f, {"sheet_name": table.sheet[:255]}, {}) for f in extract_table(table, client or make_llm_client())]
        else:
            pages = session.scalars(select(Page).where(Page.document_id == document_id, Page.page_no >= seg["start"],
                                                       Page.page_no <= seg["end"]).order_by(Page.page_no)).all()
            text_ = "\n\n".join(f"--- page {p.page_no} ---\n{p.text}" for p in pages)
            meta = {"pages": seg["end"] - seg["start"] + 1, "truncated": len(text_) > MAX_CHARS}
            session.commit()
            results = [(extract_invoice(text_, client or make_llm_client()), {}, meta)]
        _store(session, document_id, seg, results)


def record_failed_segment(session: Session, document_id: int, seg: dict, err: Exception | str) -> None:
    """Extraction of one invoice gave up: keep an empty placeholder flagged for manual entry,
    so the rest of the document is still delivered."""
    session.rollback()
    _store(session, document_id, seg, [(None, {}, {"extraction_error": str(err)[:500]})])
    session.commit()


# --------------------------------------------------------------------------- validation
def to_fields(inv: Invoice) -> InvoiceFields:
    return InvoiceFields(
        **{f: getattr(inv, f) for f in FIELDS},
        line_items=[{"description": li.description, "quantity": li.quantity, "unit_price": li.unit_price,
                     "amount": li.amount} for li in inv.line_items],
        field_confidence=inv.field_confidence or {})


def _meta_issues(inv: Invoice) -> list[Issue] | None:
    """Issues about how the invoice was extracted. None means extraction failed outright."""
    meta = (inv.raw_extraction or {}).get("_meta") or {}
    if meta.get("extraction_error"):
        return None
    out = []
    if meta.get("truncated"):
        out.append(Issue(code="SEGMENT_TRUNCATED", field=None, severity="warning",
                         message=f"Only part of this invoice was read: its text is longer than {MAX_CHARS:,} characters"))
    if meta.get("pages", 0) > LONG_SEGMENT_PAGES:
        out.append(Issue(code="LONG_SEGMENT", field=None, severity="warning",
                         message=f"{meta['pages']} pages were read as one invoice; check whether it holds several"))
    return out


def revalidate(session: Session, inv: Invoice) -> None:
    """Re-run all rules for one invoice and replace its stored validation errors."""
    fields = to_fields(inv)
    meta_issues = _meta_issues(inv)
    if meta_issues is None:
        error = inv.raw_extraction["_meta"]["extraction_error"]
        issues = [Issue(code="EXTRACTION_FAILED", field=None, severity="error",
                        message=f"Automatic extraction failed ({error}); enter the values manually")]
    else:
        issues = validate_invoice(fields) + meta_issues + check_cross_document(session, inv)
    session.execute(delete(ValidationError).where(ValidationError.invoice_id == inv.id))
    session.add_all(ValidationError(invoice_id=inv.id, code=i.code, field=i.field, severity=i.severity,
                                    message=i.message, related_invoice_id=i.related_invoice_id) for i in issues)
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
    session.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": LINK_LOCK})
    touched_docs = set()
    for inv in invoices:
        revalidate(session, inv)
        for other in matching_invoices(session, inv):
            revalidate(session, other)
            touched_docs.add(other.document_id)
    for doc_id in touched_docs:
        refresh_document_status(session, doc_id)


def link(session: Session, document_id: int) -> bool:
    """Validate all invoices of the document and link them to other documents. Short transaction,
    serialized by an advisory lock so two documents finishing together still see each other.
    Returns False when the document already failed."""
    with job(session, document_id, JobStage.finalize):
        doc = session.get(Document, document_id)
        if doc.status == DocStatus.failed.value:
            return False
        invoices = session.scalars(select(Invoice).where(Invoice.document_id == document_id)
                                   .order_by(Invoice.page_start)).all()
        validate_and_link(session, list(invoices))
        doc.error = None if invoices else "no invoice found"
        doc.status = DocStatus.completed.value  # refresh_document_status decides the final value
        refresh_document_status(session, document_id)
        return True


def index(session: Session, document_id: int) -> None:
    with job(session, document_id, JobStage.index):
        index_document(session, document_id)


# --------------------------------------------------------------------------- reprocess
def reprocess(session: Session, document_id: int) -> None:
    """Run the whole pipeline again (e.g. after a failure or an LLM outage).
    Job history is kept; pages, invoices and search chunks are rebuilt."""
    from .tasks import process_document
    doc = session.get(Document, document_id)
    partners = [o for inv in doc.invoices for o in matching_invoices(session, inv)]
    for table in (Chunk, Page, Invoice):
        session.execute(delete(table).where(table.document_id == document_id))
    session.flush()
    if partners:  # their duplicate / mismatch flags pointed at invoices that no longer exist
        validate_and_link(session, partners)
    doc.status, doc.error, doc.error_code = DocStatus.queued.value, None, None
    session.commit()
    process_document.delay(document_id)
