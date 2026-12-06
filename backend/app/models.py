"""ORM models. Schema is documented in docs/design.md ("Data model")."""
from __future__ import annotations

import enum
from datetime import date, datetime
from decimal import Decimal

from pgvector.sqlalchemy import Vector
from sqlalchemy import (BigInteger, Boolean, Computed, Date, DateTime, Float, ForeignKey, Index, Integer,
                        Numeric, String, Text, func)
from sqlalchemy.dialects.postgresql import JSONB, TSVECTOR
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, object_session, relationship

EMBED_DIM = 384


class Base(DeclarativeBase):
    pass


class DocStatus(str, enum.Enum):
    queued = "queued"
    processing = "processing"
    completed = "completed"
    needs_review = "needs_review"
    failed = "failed"


class JobStatus(str, enum.Enum):
    queued = "queued"
    running = "running"
    succeeded = "succeeded"
    failed = "failed"
    dead = "dead"


class JobStage(str, enum.Enum):
    ingest = "ingest"
    page = "page"
    extract = "extract"
    finalize = "finalize"  # link + validate (short, serialized)
    index = "index"


def _ts() -> Mapped[datetime]:
    return mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class Document(Base):
    __tablename__ = "documents"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    filename: Mapped[str] = mapped_column(String(512))
    file_type: Mapped[str] = mapped_column(String(8))
    sha256: Mapped[str] = mapped_column(String(64), unique=True)
    size_bytes: Mapped[int] = mapped_column(BigInteger)
    storage_key: Mapped[str] = mapped_column(String(512))
    page_count: Mapped[int | None] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(16), default=DocStatus.queued.value, index=True)
    error: Mapped[str | None] = mapped_column(Text)
    error_code: Mapped[str | None] = mapped_column(String(32))  # stable machine code for the UI
    created_at: Mapped[datetime] = _ts()
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(),
                                                 onupdate=func.now())

    pages: Mapped[list[Page]] = relationship(back_populates="document", cascade="all, delete-orphan",
                                             order_by="Page.page_no")
    invoices: Mapped[list[Invoice]] = relationship(back_populates="document", cascade="all, delete-orphan",
                                                   order_by="Invoice.id")
    jobs: Mapped[list[ProcessingJob]] = relationship(back_populates="document", cascade="all, delete-orphan",
                                                     order_by="ProcessingJob.id")


class Page(Base):
    __tablename__ = "pages"
    __table_args__ = (Index("ix_pages_doc_page", "document_id", "page_no", unique=True),
                      Index("ix_pages_tsv", "tsv", postgresql_using="gin"))
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    document_id: Mapped[int] = mapped_column(ForeignKey("documents.id", ondelete="CASCADE"))
    page_no: Mapped[int] = mapped_column(Integer)
    text: Mapped[str] = mapped_column(Text, default="")
    method: Mapped[str] = mapped_column(String(8))  # text | ocr | sheet
    ocr_confidence: Mapped[float | None] = mapped_column(Float)
    image_key: Mapped[str | None] = mapped_column(String(512))
    tsv = mapped_column(TSVECTOR, Computed("to_tsvector('english', coalesce(text, ''))", persisted=True))

    document: Mapped[Document] = relationship(back_populates="pages")


class Invoice(Base):
    __tablename__ = "invoices"
    # The functional index on (lower(trim(supplier_name)), upper(invoice_number)) used by the
    # duplicate / cross-document check is created in migration 0001.
    __table_args__ = (Index("ix_invoices_search_tsv", "search_tsv", postgresql_using="gin"),)
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    document_id: Mapped[int] = mapped_column(ForeignKey("documents.id", ondelete="CASCADE"), index=True)
    page_start: Mapped[int | None] = mapped_column(Integer)
    page_end: Mapped[int | None] = mapped_column(Integer)
    sheet_name: Mapped[str | None] = mapped_column(String(255))
    invoice_number: Mapped[str | None] = mapped_column(String(128))
    invoice_date: Mapped[date | None] = mapped_column(Date, index=True)
    supplier_name: Mapped[str | None] = mapped_column(String(512))
    customer_name: Mapped[str | None] = mapped_column(String(512))
    subtotal: Mapped[Decimal | None] = mapped_column(Numeric(18, 2))
    tax: Mapped[Decimal | None] = mapped_column(Numeric(18, 2))
    total: Mapped[Decimal | None] = mapped_column(Numeric(18, 2), index=True)
    currency: Mapped[str | None] = mapped_column(String(3), index=True)
    raw_extraction: Mapped[dict | None] = mapped_column(JSONB)
    field_confidence: Mapped[dict] = mapped_column(JSONB, default=dict)
    needs_review: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    created_at: Mapped[datetime] = _ts()
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(),
                                                 onupdate=func.now())
    search_tsv = mapped_column(TSVECTOR, Computed(
        "to_tsvector('simple', coalesce(invoice_number,'') || ' ' || coalesce(supplier_name,'') || ' ' "
        "|| coalesce(customer_name,''))", persisted=True))

    document: Mapped[Document] = relationship(back_populates="invoices")

    # summaries for the web app (validation_errors is ordered by id: errors are reported first)
    @property
    def issue_count(self) -> int:
        return len(self.validation_errors)

    @property
    def error_count(self) -> int:
        return sum(1 for e in self.validation_errors if e.severity == "error")

    @property
    def top_issue(self) -> str | None:
        first = next((e for e in self.validation_errors if e.severity == "error"), None) or \
            next(iter(self.validation_errors), None)
        return first.message if first else None

    line_items: Mapped[list[LineItem]] = relationship(back_populates="invoice", cascade="all, delete-orphan",
                                                      order_by="LineItem.position")
    validation_errors: Mapped[list[ValidationError]] = relationship(
        back_populates="invoice", cascade="all, delete-orphan", order_by="ValidationError.id")
    corrections: Mapped[list[Correction]] = relationship(back_populates="invoice", cascade="all, delete-orphan",
                                                         order_by="Correction.id")


class LineItem(Base):
    __tablename__ = "line_items"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    invoice_id: Mapped[int] = mapped_column(ForeignKey("invoices.id", ondelete="CASCADE"), index=True)
    position: Mapped[int] = mapped_column(Integer)
    description: Mapped[str | None] = mapped_column(Text)
    quantity: Mapped[Decimal | None] = mapped_column(Numeric(18, 4))
    unit_price: Mapped[Decimal | None] = mapped_column(Numeric(18, 4))
    amount: Mapped[Decimal | None] = mapped_column(Numeric(18, 2))

    invoice: Mapped[Invoice] = relationship(back_populates="line_items")


class ValidationError(Base):
    __tablename__ = "validation_errors"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    invoice_id: Mapped[int] = mapped_column(ForeignKey("invoices.id", ondelete="CASCADE"), index=True)
    code: Mapped[str] = mapped_column(String(48), index=True)
    field: Mapped[str | None] = mapped_column(String(48))
    severity: Mapped[str] = mapped_column(String(8))  # error | warning
    message: Mapped[str] = mapped_column(Text)
    related_invoice_id: Mapped[int | None] = mapped_column(BigInteger)  # duplicate / mismatch counterpart
    created_at: Mapped[datetime] = _ts()

    invoice: Mapped[Invoice] = relationship(back_populates="validation_errors")

    @property
    def related_document_id(self) -> int | None:
        if self.related_invoice_id is None:
            return None
        other = object_session(self).get(Invoice, self.related_invoice_id)
        return other.document_id if other else None


class Correction(Base):
    """Append-only audit trail of manual edits."""
    __tablename__ = "corrections"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    invoice_id: Mapped[int] = mapped_column(ForeignKey("invoices.id", ondelete="CASCADE"), index=True)
    field: Mapped[str] = mapped_column(String(48))
    old_value: Mapped[str | None] = mapped_column(Text)
    new_value: Mapped[str | None] = mapped_column(Text)
    corrected_by: Mapped[str] = mapped_column(String(128))
    created_at: Mapped[datetime] = _ts()

    invoice: Mapped[Invoice] = relationship(back_populates="corrections")


class ProcessingJob(Base):
    __tablename__ = "processing_jobs"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    document_id: Mapped[int] = mapped_column(ForeignKey("documents.id", ondelete="CASCADE"), index=True)
    stage: Mapped[str] = mapped_column(String(16))
    page_no: Mapped[int | None] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(16), default=JobStatus.queued.value, index=True)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    error: Mapped[str | None] = mapped_column(Text)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    document: Mapped[Document] = relationship(back_populates="jobs")


class Chunk(Base):
    __tablename__ = "chunks"
    __table_args__ = (Index("ix_chunks_embedding", "embedding", postgresql_using="hnsw",
                            postgresql_ops={"embedding": "vector_cosine_ops"}),)
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    document_id: Mapped[int] = mapped_column(ForeignKey("documents.id", ondelete="CASCADE"), index=True)
    invoice_id: Mapped[int | None] = mapped_column(ForeignKey("invoices.id", ondelete="CASCADE"), index=True)
    page_no: Mapped[int | None] = mapped_column(Integer)
    kind: Mapped[str] = mapped_column(String(8), default="page", server_default="page")  # page | summary
    content: Mapped[str] = mapped_column(Text)
    embedding = mapped_column(Vector(EMBED_DIM))


def preload_related(session, errors: list[ValidationError]) -> None:
    """Load the counterpart invoices of duplicate / mismatch issues in one query, so that
    ValidationError.related_document_id is answered from the identity map."""
    ids = {e.related_invoice_id for e in errors if e.related_invoice_id is not None}
    if ids:
        from sqlalchemy import select
        session.scalars(select(Invoice).where(Invoice.id.in_(ids))).all()
