from datetime import date
from decimal import Decimal

from app.models import Document, Invoice
from app.validate.cross import check_cross_document, matching_invoices


def make(session, sha, filename, **fields):
    d = Document(filename=filename, file_type=filename.rsplit(".", 1)[1], sha256=sha * 64, size_bytes=1,
                 storage_key="k")
    session.add(d)
    session.flush()
    base = dict(invoice_number="INV-1001", supplier_name="Acme Supplies Ltd", total=Decimal("120.00"),
                invoice_date=date(2026, 3, 15), currency="GBP")
    i = Invoice(document_id=d.id, **{**base, **fields})
    session.add(i)
    session.flush()
    return i


def test_duplicate_same_values(db_session):
    a = make(db_session, "a", "a.pdf")
    b = make(db_session, "b", "b.pdf")
    issues = check_cross_document(db_session, b)
    assert [(i.code, i.severity) for i in issues] == [("DUPLICATE_INVOICE", "warning")]
    assert issues[0].message == "Also uploaded as a.pdf" and issues[0].related_invoice_id == a.id


def test_cross_mismatch_total(db_session):
    make(db_session, "a", "a.pdf")
    b = make(db_session, "b", "export.xlsx", total=Decimal("125.00"))
    issues = check_cross_document(db_session, b)
    assert [(i.code, i.severity, i.field) for i in issues] == [("CROSS_DOC_MISMATCH", "error", "total")]
    assert issues[0].message == "The copy in a.pdf differs: total 120.00 there, 125.00 here"


def test_supplier_matching_is_lenient(db_session):
    make(db_session, "a", "a.pdf")
    b = make(db_session, "b", "b.xlsx", supplier_name="ACME SUPPLIES LIMITED", invoice_number="inv-1001")
    assert [i.code for i in check_cross_document(db_session, b)] == ["DUPLICATE_INVOICE"]


def test_different_supplier_not_matched(db_session):
    make(db_session, "a", "a.pdf")
    b = make(db_session, "b", "b.pdf", supplier_name="Globex Corp")
    assert check_cross_document(db_session, b) == []


def test_same_document_ignored(db_session):
    a = make(db_session, "a", "a.pdf")
    db_session.add(Invoice(document_id=a.document_id, invoice_number="INV-1001", supplier_name="Acme Supplies Ltd",
                           total=Decimal("1")))
    db_session.flush()
    assert check_cross_document(db_session, a) == []


def test_missing_key_fields_skipped(db_session):
    make(db_session, "a", "a.pdf")
    b = make(db_session, "b", "b.pdf", invoice_number=None)
    assert check_cross_document(db_session, b) == []
    assert matching_invoices(db_session, b) == []
