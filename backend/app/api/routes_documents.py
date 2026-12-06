from datetime import datetime, timedelta, timezone
from functools import lru_cache

from fastapi import APIRouter, Depends, File, HTTPException, Request, Response, UploadFile
from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from .. import pipeline, storage
from ..config import get_settings
from ..db import get_session
from ..ingest.render import render_page
from ..ingest.sheet import parse_spreadsheet
from ..ingest.types import CONTENT_TYPES, CorruptFileError, FileType, UnsupportedFileError
from ..models import DocStatus, Document, Invoice, JobStage, JobStatus, Page, ProcessingJob, preload_related
from ..tasks import process_document
from .deps import limiter, require_api_key
from .schemas import DocumentDetail, DocumentList, DocumentOut, PageOut, SheetTableOut, StatusOut, UploadResult

@lru_cache(maxsize=2)
def original_bytes(storage_key: str) -> bytes:
    """Rendering pages of one document back to back must not download the original each time."""
    return storage.get_bytes(storage_key)


router = APIRouter(prefix="/api/documents", tags=["documents"], dependencies=[Depends(require_api_key)])
MAX_FILES = 50
CHUNK = 1024 * 1024


class TooLarge(Exception):
    pass


def _read_capped(f: UploadFile, limit: int) -> bytes:
    buf = bytearray()
    while chunk := f.file.read(CHUNK):
        buf += chunk
        if len(buf) > limit:
            raise TooLarge
    return bytes(buf)


def _get_doc(session: Session, doc_id: int) -> Document:
    doc = session.get(Document, doc_id)
    if doc is None:
        raise HTTPException(404, "document not found")
    return doc


@router.post("", status_code=202, response_model=list[UploadResult])
@limiter.limit("120/minute")  # the web app sends one request per file
def upload(request: Request, files: list[UploadFile] = File(...), session: Session = Depends(get_session)):
    """Sync handler: FastAPI runs it in a worker thread, so hashing and storing a 200 MB file
    does not stall other requests."""
    if not 1 <= len(files) <= MAX_FILES:
        raise HTTPException(422, f"send between 1 and {MAX_FILES} files")
    limit = get_settings().max_upload_mb * 1024 * 1024
    results: list[UploadResult] = []
    rejected_codes = []
    for f in files:
        name = (f.filename or "upload").replace("\\", "/").rsplit("/", 1)[-1]
        try:
            data = _read_capped(f, limit)
            doc, created = pipeline.create_document(session, name, data)
        except TooLarge:
            rejected_codes.append(413)
            results.append(UploadResult(id=None, filename=name, status="rejected",
                                        error=f"file larger than {get_settings().max_upload_mb} MB"))
            continue
        except UnsupportedFileError as e:
            rejected_codes.append(415)
            results.append(UploadResult(id=None, filename=name, status="rejected", error=str(e)))
            continue
        if created and doc.status == DocStatus.queued.value:
            try:
                process_document.delay(doc.id)
            except Exception as e:  # noqa: BLE001 - broker down: say so instead of leaving it queued forever
                pipeline.fail_document(session, doc.id, f"could not queue for processing ({type(e).__name__}); "
                                                        "use reprocess when the service is back")
            session.refresh(doc)
        results.append(UploadResult(id=doc.id, filename=name, status=doc.status, error=doc.error,
                                    duplicate_of=None if created else doc.id))
    if len(rejected_codes) == len(results):  # nothing accepted: answer with the error status
        raise HTTPException(rejected_codes[0], results[0].error)
    return results


@router.get("", response_model=DocumentList)
def list_documents(status: str | None = None, q: str | None = None, limit: int = 50, offset: int = 0,
                   session: Session = Depends(get_session)):
    limit = max(1, min(limit, 200))
    conds = []
    if status:
        conds.append(Document.status == status)
    if q:
        conds.append(Document.filename.ilike(f"%{q}%"))
    total = session.scalar(select(func.count(Document.id)).where(*conds))
    counts = (select(Invoice.document_id, func.count(Invoice.id).label("n")).group_by(Invoice.document_id)
              .subquery())
    rows = session.execute(select(Document, func.coalesce(counts.c.n, 0))
                           .outerjoin(counts, counts.c.document_id == Document.id).where(*conds)
                           .order_by(Document.id.desc()).offset(offset).limit(limit)).all()
    items = [DocumentOut.model_validate(d).model_copy(update={"invoice_count": n}) for d, n in rows]
    return DocumentList(items=items, total=total)


@router.get("/{doc_id}", response_model=DocumentDetail)
def get_document(doc_id: int, session: Session = Depends(get_session)):
    # a fixed number of queries however many invoices and issues the document has (it is polled)
    doc = session.scalar(select(Document).where(Document.id == doc_id).options(
        selectinload(Document.invoices).selectinload(Invoice.validation_errors), selectinload(Document.jobs)))
    if doc is None:
        raise HTTPException(404, "document not found")
    preload_related(session, [e for inv in doc.invoices for e in inv.validation_errors])
    out = DocumentDetail.model_validate(doc)
    return out.model_copy(update={"invoice_count": len(doc.invoices)})


STAGE_WORDS = {JobStage.ingest.value: "reading", JobStage.page.value: "reading",
               JobStage.extract.value: "extracting", JobStage.finalize.value: "checking",
               JobStage.index.value: "indexing"}


@router.get("/{doc_id}/status", response_model=StatusOut)
def get_status(doc_id: int, session: Session = Depends(get_session)):
    """Progress of the current run only: job rows of earlier runs (before a reprocess) are ignored."""
    doc = _get_doc(session, doc_id)
    finished = (JobStatus.succeeded.value, JobStatus.failed.value, JobStatus.dead.value)
    ftype = FileType(doc.file_type) if doc.file_type in FileType._value2member_map_ else None
    sheet_count = doc.page_count if ftype is not None and ftype.is_sheet else None
    base = dict(status=doc.status, pages_total=doc.page_count, error=doc.error, error_code=doc.error_code,
                sheet_count=sheet_count)
    if doc.status == DocStatus.queued.value:
        return StatusOut(**base, stage="queued", pages_done=0)

    run_start = session.scalar(select(func.max(ProcessingJob.id)).where(
        ProcessingJob.document_id == doc_id, ProcessingJob.stage == JobStage.ingest.value)) or 0
    jobs = session.scalars(select(ProcessingJob).where(ProcessingJob.document_id == doc_id,
                                                       ProcessingJob.id >= run_start)
                           .order_by(ProcessingJob.id)).all()
    if ftype == FileType.PDF:
        done = len({j.page_no for j in jobs if j.stage == JobStage.page.value and j.status in finished})
    else:
        ingested = any(j.stage == JobStage.ingest.value and j.status == JobStatus.succeeded.value for j in jobs)
        done = (doc.page_count or 0) if ingested else 0
    segments = [j for j in jobs if j.stage == JobStage.extract.value and j.page_no is not None]
    ocr_pages = session.scalar(select(func.count(Page.id)).where(Page.document_id == doc_id, Page.method == "ocr"))

    if doc.status == DocStatus.failed.value:
        stage = "failed"
    elif any(j.stage == JobStage.index.value and j.status in finished for j in jobs):
        stage = "done"
    elif doc.status in (DocStatus.completed.value, DocStatus.needs_review.value):
        stage = "indexing"
    else:
        stage = STAGE_WORDS.get(jobs[-1].stage, "reading") if jobs else "reading"
    return StatusOut(**base, stage=stage, pages_done=done, ocr_pages=ocr_pages or 0,
                     invoices_total=len(segments), invoices_done=sum(1 for j in segments if j.status in finished))


@router.get("/{doc_id}/file")
def get_file(doc_id: int, session: Session = Depends(get_session)):
    doc = _get_doc(session, doc_id)
    data = storage.get_bytes(doc.storage_key)
    ctype = CONTENT_TYPES.get(FileType(doc.file_type), "application/octet-stream") \
        if doc.file_type in FileType._value2member_map_ else "application/octet-stream"
    safe = "".join(c for c in doc.filename if c.isalnum() or c in "._- ")[:200] or "document"
    return Response(content=data, media_type=ctype,
                    headers={"Content-Disposition": f'attachment; filename="{safe}"'})


@router.get("/{doc_id}/pages/{page_no}", response_model=PageOut)
def get_page(doc_id: int, page_no: int, session: Session = Depends(get_session)):
    _get_doc(session, doc_id)
    page = session.scalar(select(Page).where(Page.document_id == doc_id, Page.page_no == page_no))
    if page is None:
        raise HTTPException(404, "page not found")
    return page


@router.get("/{doc_id}/pages/{page_no}/image")
def get_page_image(doc_id: int, page_no: int, width: int = 1200, session: Session = Depends(get_session)):
    """PNG of one PDF page or image frame, rendered on first request and cached in object storage."""
    doc = _get_doc(session, doc_id)
    if doc.file_type not in FileType._value2member_map_ or FileType(doc.file_type).is_sheet:
        raise HTTPException(404, "no page image for spreadsheets")
    width = max(200, min(width, 2000))
    key = storage.render_key(doc.sha256, page_no, width)
    if storage.exists(key):
        png = storage.get_bytes(key)
    else:
        try:
            png = render_page(original_bytes(doc.storage_key), FileType(doc.file_type), page_no, width)
        except IndexError:
            raise HTTPException(404, "page not found") from None
        except CorruptFileError as e:
            raise HTTPException(422, str(e)) from e
        storage.put_bytes(key, png, "image/png")
    return Response(content=png, media_type="image/png", headers={"Cache-Control": "private, max-age=86400"})


@router.get("/{doc_id}/tables", response_model=list[SheetTableOut])
def get_tables(doc_id: int, session: Session = Depends(get_session)):
    """The parsed sheets of a spreadsheet document."""
    doc = _get_doc(session, doc_id)
    if doc.file_type not in FileType._value2member_map_ or not FileType(doc.file_type).is_sheet:
        raise HTTPException(404, "tables exist only for spreadsheets")
    try:
        tables = parse_spreadsheet(original_bytes(doc.storage_key), FileType(doc.file_type))
    except CorruptFileError as e:
        raise HTTPException(422, str(e)) from e
    return [SheetTableOut(sheet=t.sheet, header=t.header, rows=t.rows) for t in tables]


@router.post("/{doc_id}/reprocess", status_code=202, response_model=DocumentOut)
def reprocess(doc_id: int, session: Session = Depends(get_session)):
    doc = _get_doc(session, doc_id)
    stale_before = datetime.now(timezone.utc) - timedelta(minutes=get_settings().stale_minutes)
    if doc.status in (DocStatus.processing.value, DocStatus.queued.value) and doc.updated_at > stale_before:
        raise HTTPException(409, f"document is {doc.status}; it can be reprocessed if it is still "
                                 f"{doc.status} after {get_settings().stale_minutes} minutes")
    pipeline.reprocess(session, doc_id)
    session.expire_all()
    return _get_doc(session, doc_id)
