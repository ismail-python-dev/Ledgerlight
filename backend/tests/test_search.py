from datetime import date
from decimal import Decimal

from sqlalchemy import text

from app.models import Chunk, Document, Invoice, Page
from app.search.query import SearchFilters, index_document, search


def seed(session):
    docs = []
    for sha, fname, supplier, cur, total, body in [
        ("a", "acme.pdf", "Acme Supplies Ltd", "GBP", "120.00", "Acme Supplies invoice. Widget 2 x 30. Gadget 1 x 40."),
        ("b", "globex.pdf", "Globex Corp", "USD", "500.00", "Globex consulting services, cloud hosting for March."),
    ]:
        d = Document(filename=fname, file_type="pdf", sha256=sha * 64, size_bytes=1, storage_key="k",
                     status="completed", page_count=1)
        session.add(d)
        session.flush()
        session.add(Page(document_id=d.id, page_no=1, text=body, method="text"))
        session.add(Invoice(document_id=d.id, page_start=1, page_end=1, invoice_number=f"N-{sha}",
                            supplier_name=supplier, customer_name="Initech", currency=cur, total=Decimal(total),
                            invoice_date=date(2026, 3, 1)))
        session.flush()
        index_document(session, d.id)
        docs.append(d)
    return docs


def test_keyword_finds_supplier(db_session):
    acme, _ = seed(db_session)
    hits = search(db_session, "acme", mode="keyword")
    assert hits and hits[0].document_id == acme.id and hits[0].supplier_name == "Acme Supplies Ltd"


def test_keyword_matches_page_text_only(db_session):
    _, globex = seed(db_session)
    hits = search(db_session, "hosting", mode="keyword")
    assert [h.document_id for h in hits] == [globex.id]
    assert "hosting" in hits[0].snippet.lower()


def test_semantic_returns_ranked(db_session):
    acme, _ = seed(db_session)
    hits = search(db_session, "widget gadget", mode="semantic")
    assert hits[0].document_id == acme.id


def test_hybrid_dedup(db_session):
    seed(db_session)
    hits = search(db_session, "acme widget invoice", mode="hybrid")
    keys = [(h.document_id, h.invoice_id) for h in hits]
    assert len(keys) == len(set(keys))


def test_filters_only(db_session):
    _, globex = seed(db_session)
    hits = search(db_session, None, filters=SearchFilters(currency="USD"))
    assert [h.document_id for h in hits] == [globex.id]


def test_filters_combine_with_query(db_session):
    seed(db_session)
    assert search(db_session, "acme", mode="keyword", filters=SearchFilters(min_total=Decimal("200"))) == []
    assert len(search(db_session, None, filters=SearchFilters(supplier="glob"))) == 1


def test_reindex_replaces_chunks(db_session):
    acme, _ = seed(db_session)
    count = lambda: db_session.query(Chunk).filter_by(document_id=acme.id).count()  # noqa: E731
    first = count()
    assert index_document(db_session, acme.id) == first and count() == first


def test_sql_injection_safe(db_session):
    seed(db_session)
    for mode in ("keyword", "semantic", "hybrid"):
        search(db_session, "'; drop table invoices;--", mode=mode)
    assert db_session.execute(text("select count(*) from invoices")).scalar() == 2


def test_summary_without_items_has_no_dangling_label():
    from app.models import Invoice
    from app.search.query import invoice_summary
    inv = Invoice(invoice_number="A-1", supplier_name="Acme", customer_name=None, currency="GBP")
    inv.line_items = []
    text_ = invoice_summary(inv)
    assert "Items" not in text_ and text_.endswith("GBP.")


def test_keyword_field_hit_snippet_highlights_the_match(db_session):
    seed(db_session)
    hit = search(db_session, "acme", mode="keyword")[0]
    assert "«Acme»" in hit.snippet
