from datetime import date
from decimal import Decimal
from typing import Literal

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..db import get_session
from ..models import DocStatus, Document, Invoice, JobStatus, ProcessingJob
from ..search.query import SearchFilters, SearchHit, search
from .deps import require_api_key
from .schemas import FailedJobOut, StatsOut

router = APIRouter(prefix="/api", tags=["search"], dependencies=[Depends(require_api_key)])


@router.get("/search", response_model=list[SearchHit])
def search_documents(q: str | None = Query(None, max_length=500),
                     mode: Literal["keyword", "semantic", "hybrid"] = "hybrid",
                     supplier: str | None = None, currency: str | None = None, status: str | None = None,
                     needs_review: bool | None = None, date_from: date | None = None, date_to: date | None = None,
                     min_total: Decimal | None = None, max_total: Decimal | None = None,
                     sort: Literal["relevance", "newest", "date"] = "relevance",
                     limit: int = Query(20, ge=1, le=100), offset: int = Query(0, ge=0),
                     session: Session = Depends(get_session)):
    filters = SearchFilters(supplier=supplier, currency=currency, status=status, needs_review=needs_review,
                            date_from=date_from, date_to=date_to, min_total=min_total, max_total=max_total)
    return search(session, q, mode=mode, filters=filters, limit=limit, offset=offset, sort=sort)


@router.get("/stats", response_model=StatsOut)
def stats(session: Session = Depends(get_session)):
    """Counts for the navigation badge and empty states."""
    by_status = dict(session.execute(select(Document.status, func.count(Document.id)).group_by(Document.status)).all())
    return StatsOut(
        documents=sum(by_status.values()),
        invoices=session.scalar(select(func.count(Invoice.id))) or 0,
        needs_review=session.scalar(select(func.count(Invoice.id)).where(Invoice.needs_review.is_(True))) or 0,
        failed=by_status.get(DocStatus.failed.value, 0),
        processing=by_status.get(DocStatus.queued.value, 0) + by_status.get(DocStatus.processing.value, 0))


@router.get("/jobs", response_model=list[FailedJobOut])
def failed_jobs(status: Literal["failed", "dead", "all"] = "all", limit: int = Query(100, ge=1, le=500),
                session: Session = Depends(get_session)):
    statuses = [JobStatus.failed.value, JobStatus.dead.value] if status == "all" else [status]
    rows = session.execute(select(ProcessingJob, Document.filename).join(Document)
                           .where(ProcessingJob.status.in_(statuses))
                           .order_by(ProcessingJob.id.desc()).limit(limit)).all()
    return [FailedJobOut.model_validate({**{k: getattr(j, k) for k in FailedJobOut.model_fields if k != "filename"},
                                         "filename": fn}) for j, fn in rows]
