"""Search over processed documents.

keyword   Postgres full-text search on page text and invoice fields (ts_rank_cd)
semantic  pgvector cosine similarity over chunk embeddings
hybrid    Reciprocal Rank Fusion (k=60) of both lists
Filters are invoice-level and apply in every mode. All SQL is parameterised.
"""
from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel
from sqlalchemy import and_, delete, func, literal, or_, select
from sqlalchemy.orm import Session, selectinload

from ..models import Chunk, Document, Invoice, Page
from . import embed

RRF_K = 60
CHUNK_CHARS, CHUNK_OVERLAP = 1000, 150


class SearchFilters(BaseModel):
    supplier: str | None = None
    currency: str | None = None
    status: str | None = None
    needs_review: bool | None = None
    date_from: date | None = None
    date_to: date | None = None
    min_total: Decimal | None = None
    max_total: Decimal | None = None

    def active(self) -> bool:
        return any(v is not None for v in self.model_dump().values())


class SearchHit(BaseModel):
    invoice_id: int | None
    document_id: int
    filename: str
    page_no: int | None = None
    snippet: str = ""
    score: float
    invoice_number: str | None = None
    supplier_name: str | None = None
    customer_name: str | None = None
    total: Decimal | None = None
    currency: str | None = None
    invoice_date: date | None = None
    needs_review: bool | None = None
    top_issue: str | None = None


def _conditions(f: SearchFilters) -> list:
    c = []
    if f.supplier:
        c.append(Invoice.supplier_name.ilike(f"%{f.supplier}%"))
    if f.currency:
        c.append(Invoice.currency == f.currency.upper())
    if f.status:
        c.append(Document.status == f.status)
    if f.needs_review is not None:
        c.append(Invoice.needs_review == f.needs_review)
    if f.date_from:
        c.append(Invoice.invoice_date >= f.date_from)
    if f.date_to:
        c.append(Invoice.invoice_date <= f.date_to)
    if f.min_total is not None:
        c.append(Invoice.total >= f.min_total)
    if f.max_total is not None:
        c.append(Invoice.total <= f.max_total)
    return c


def _page_invoice_join(page_no_col, doc_id_col):
    return and_(Invoice.document_id == doc_id_col,
                page_no_col >= func.coalesce(Invoice.page_start, 1),
                page_no_col <= func.coalesce(Invoice.page_end, 2_147_483_647))


def _hit(row, score: float, snippet: str = "", page_no: int | None = None) -> SearchHit:
    doc, inv = row.Document, row.Invoice
    return SearchHit(
        invoice_id=inv.id if inv else None, document_id=doc.id, filename=doc.filename, page_no=page_no,
        snippet=snippet, score=score,
        **({k: getattr(inv, k) for k in ("invoice_number", "supplier_name", "customer_name", "total", "currency",
                                          "invoice_date", "needs_review", "top_issue")} if inv else {}))


def _dedupe(hits: list[SearchHit]) -> list[SearchHit]:
    seen, out = set(), []
    for h in hits:
        key = (h.document_id, h.invoice_id)
        if key not in seen:
            seen.add(key)
            out.append(h)
    return out


def _keyword(session: Session, q: str, f: SearchFilters, n: int) -> list[SearchHit]:
    conds = _conditions(f)
    tq_en, tq_simple = func.websearch_to_tsquery("english", q), func.websearch_to_tsquery("simple", q)

    page_rank = func.ts_rank_cd(Page.tsv, tq_en)
    snippet = func.ts_headline("english", Page.text, tq_en,
                               "MaxFragments=2, MaxWords=18, MinWords=6, StartSel=«, StopSel=»")
    pages = session.execute(
        select(Document, Invoice, Page.page_no, page_rank.label("rank"), snippet.label("snippet"))
        .join(Page, Page.document_id == Document.id)
        .outerjoin(Invoice, _page_invoice_join(Page.page_no, Page.document_id))
        .where(Page.tsv.op("@@")(tq_en), *conds)
        .options(selectinload(Invoice.validation_errors))
        .order_by(page_rank.desc()).limit(n)).all()

    inv_rank = func.ts_rank_cd(Invoice.search_tsv, tq_simple) + literal(1.0)  # field hits outrank body hits
    fields_text = func.concat_ws(" · ", Invoice.invoice_number, Invoice.supplier_name, Invoice.customer_name)
    inv_snippet = func.ts_headline("simple", fields_text, tq_simple, "HighlightAll=true, StartSel=«, StopSel=»")
    invoices = session.execute(
        select(Document, Invoice, inv_rank.label("rank"), inv_snippet.label("snippet"))
        .join(Invoice, Invoice.document_id == Document.id)
        .where(Invoice.search_tsv.op("@@")(tq_simple), *conds)
        .options(selectinload(Invoice.validation_errors))
        .order_by(inv_rank.desc()).limit(n)).all()

    hits = [_hit(r, float(r.rank), r.snippet or "", r.Invoice.page_start) for r in invoices]
    hits += [_hit(r, float(r.rank), r.snippet or "", r.page_no) for r in pages]
    return _dedupe(sorted(hits, key=lambda h: -h.score))


def _semantic(session: Session, q: str, f: SearchFilters, n: int) -> list[SearchHit]:
    vec = embed.embed_texts([q])[0]
    dist = Chunk.embedding.cosine_distance(vec)
    inv_join = or_(Invoice.id == Chunk.invoice_id,
                   and_(Chunk.invoice_id.is_(None), _page_invoice_join(Chunk.page_no, Chunk.document_id)))
    rows = session.execute(
        select(Document, Invoice, Chunk.content, Chunk.page_no, dist.label("dist"))
        .join(Chunk, Chunk.document_id == Document.id)
        .outerjoin(Invoice, inv_join)
        .where(*_conditions(f))
        .options(selectinload(Invoice.validation_errors))
        .order_by(dist).limit(n * 4)).all()
    hits = [_hit(r, 1.0 - float(r.dist), r.content[:240], r.page_no) for r in rows]
    return _dedupe(hits)[:n]


def search(session: Session, q: str | None, mode: Literal["keyword", "semantic", "hybrid"] = "hybrid",
           filters: SearchFilters | None = None, limit: int = 20, offset: int = 0,
           sort: Literal["relevance", "newest", "date"] = "relevance") -> list[SearchHit]:
    """sort: relevance (text queries), newest (most recently extracted first), date (invoice date)."""
    f = filters or SearchFilters()
    q = (q or "").strip()
    if not q:
        order = ((Invoice.created_at.desc(), Invoice.id.desc()) if sort == "newest"
                 else (Invoice.invoice_date.desc().nulls_last(), Invoice.id.desc()))
        rows = session.execute(
            select(Document, Invoice).join(Invoice, Invoice.document_id == Document.id).where(*_conditions(f))
            .options(selectinload(Invoice.validation_errors))
            .order_by(*order).offset(offset).limit(limit)).all()
        return [_hit(r, 1.0, page_no=r.Invoice.page_start) for r in rows]

    n = offset + limit
    if mode == "keyword":
        return _sorted(_keyword(session, q, f, n), sort)[offset:n]
    if mode == "semantic":
        return _sorted(_semantic(session, q, f, n), sort)[offset:n]
    fused: dict[tuple, tuple[float, SearchHit]] = {}
    for ranked in (_keyword(session, q, f, n * 2), _semantic(session, q, f, n * 2)):
        for rank, h in enumerate(ranked):
            key = (h.document_id, h.invoice_id)
            score = fused.get(key, (0.0, h))[0] + 1.0 / (RRF_K + rank + 1)
            fused[key] = (score, fused.get(key, (0.0, h))[1])
    out = [h.model_copy(update={"score": s}) for s, h in sorted(fused.values(), key=lambda x: -x[0])]
    return _sorted(out, sort)[offset:n]


def _sorted(hits: list[SearchHit], sort: str) -> list[SearchHit]:
    if sort == "newest":  # invoice ids grow with extraction time
        return sorted(hits, key=lambda h: -(h.invoice_id or 0))
    if sort == "date":
        return sorted(hits, key=lambda h: (h.invoice_date is None, -(h.invoice_date.toordinal() if h.invoice_date else 0)))
    return hits


def _windows(text: str) -> list[str]:
    text = text.strip()
    if len(text) <= CHUNK_CHARS:
        return [text] if text else []
    step = CHUNK_CHARS - CHUNK_OVERLAP
    return [text[i:i + CHUNK_CHARS] for i in range(0, len(text) - CHUNK_OVERLAP, step)]


def invoice_summary(inv: Invoice) -> str:
    parts = [f"Invoice {inv.invoice_number or 'without a number'}"]
    if inv.supplier_name:
        parts.append(f"from {inv.supplier_name}")
    if inv.customer_name:
        parts.append(f"to {inv.customer_name}")
    if inv.invoice_date:
        parts.append(f"dated {inv.invoice_date}")
    if inv.total is not None:
        parts.append(f"total {inv.total}")
    if inv.currency:
        parts.append(inv.currency)
    items = ", ".join(li.description for li in inv.line_items[:20] if li.description)
    return " ".join(parts) + "." + (f" Items: {items}" if items else "")


def index_document(session: Session, document_id: int) -> int:
    """(Re)build the semantic-search chunks of one document. Returns the number of chunks."""
    session.execute(delete(Chunk).where(Chunk.document_id == document_id))
    invoices = session.scalars(select(Invoice).where(Invoice.document_id == document_id)).all()
    pages = session.scalars(select(Page).where(Page.document_id == document_id).order_by(Page.page_no)).all()

    def owner(page_no: int) -> int | None:
        return next((i.id for i in invoices
                     if (i.page_start or 1) <= page_no <= (i.page_end or 2_147_483_647)), None)

    items: list[tuple[int | None, int | None, str, str]] = [
        (i.id, i.page_start, "summary", invoice_summary(i)) for i in invoices]
    for p in pages:
        items += [(owner(p.page_no), p.page_no, "page", w) for w in _windows(p.text or "")]
    vectors = embed.embed_texts([c for *_, c in items])
    session.add_all(Chunk(document_id=document_id, invoice_id=inv_id, page_no=page_no, kind=kind, content=content,
                          embedding=v) for (inv_id, page_no, kind, content), v in zip(items, vectors))
    session.flush()
    return len(items)


def index_invoice_summary(session: Session, inv: Invoice) -> None:
    """After a manual correction only the invoice's summary changes: re-embed that one chunk."""
    session.execute(delete(Chunk).where(Chunk.invoice_id == inv.id, Chunk.kind == "summary"))
    [vec] = embed.embed_texts([invoice_summary(inv)])
    session.add(Chunk(document_id=inv.document_id, invoice_id=inv.id, page_no=inv.page_start, kind="summary",
                      content=invoice_summary(inv), embedding=vec))
    session.flush()
