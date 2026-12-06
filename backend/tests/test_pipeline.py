import json
import re

import pytest
from sqlalchemy import select

from app import pipeline, tasks
from app.config import get_settings
from app.extract.llm import LLMClient
from app.models import Chunk, Document, Invoice, ProcessingJob, ValidationError
from tests.factories import (INVOICE_FIELDS, INVOICE_TEXT, SHEET_ROWS, make_encrypted_pdf, make_image,
                             make_text_pdf, make_xlsx)


class FakeLLM:
    """Answers with INVOICE_FIELDS, taking the invoice number from the text like a model would."""

    def __init__(self):
        self.calls = 0
        self.fail = False

    def __call__(self, messages):
        self.calls += 1
        if self.fail:
            raise TimeoutError("model timed out")
        m = re.search(r"Invoice No:\s*(\S+)", messages[-1]["content"])
        return json.dumps({**INVOICE_FIELDS, "invoice_number": m.group(1) if m else None})


@pytest.fixture
def llm(monkeypatch):
    fake = FakeLLM()
    monkeypatch.setattr(pipeline, "make_llm_client",
                        lambda: LLMClient(get_settings(), transport=fake, mode="live", sleep=lambda s: None))
    return fake


def upload(session, name, data):
    doc, created = pipeline.create_document(session, name, data)
    if created and doc.status == "queued":
        tasks.process_document.delay(doc.id)
    session.expire_all()
    return session.get(Document, doc.id)


def invoices(session, doc):
    return session.scalars(select(Invoice).where(Invoice.document_id == doc.id).order_by(Invoice.page_start)).all()


def test_text_pdf_end_to_end(clean_db, llm):
    doc = upload(clean_db, "inv.pdf", make_text_pdf([INVOICE_TEXT]))
    assert doc.status == "completed", doc.error
    [inv] = invoices(clean_db, doc)
    assert inv.invoice_number == "INV-1001" and str(inv.total) == "120.00" and len(inv.line_items) == 2
    assert inv.needs_review is False and inv.validation_errors == []
    assert clean_db.query(Chunk).filter_by(document_id=doc.id).count() > 0
    assert {j.stage for j in doc.jobs} >= {"page", "finalize"}


def test_three_invoice_pdf(clean_db, llm):
    pages = []
    for n in ("A-1", "B-2", "C-3"):
        t = INVOICE_TEXT.replace("INV-1001", n)
        pages += [t, "continued items for the same invoice"]
    doc = upload(clean_db, "bundle.pdf", make_text_pdf(pages))
    assert [(i.invoice_number, i.page_start, i.page_end) for i in invoices(clean_db, doc)] == [
        ("A-1", 1, 2), ("B-2", 3, 4), ("C-3", 5, 6)]
    assert llm.calls == 3


def test_scanned_image_end_to_end(clean_db, llm):
    doc = upload(clean_db, "scan.png", make_image(INVOICE_TEXT))
    assert doc.status == "completed", doc.error
    assert doc.pages[0].method == "ocr" and invoices(clean_db, doc)[0].invoice_number == "INV-1001"


def test_xlsx_end_to_end(clean_db, llm):
    doc = upload(clean_db, "export.xlsx", make_xlsx({"AP": SHEET_ROWS}))
    assert [i.invoice_number for i in invoices(clean_db, doc)] == ["INV-1001", "INV-1002"]
    assert llm.calls == 0


def test_corrupt_pdf_fails_cleanly(clean_db, llm):
    doc = upload(clean_db, "bad.pdf", b"%PDF-1.7\n" + b"\x00garbage" * 20)
    assert doc.status == "failed" and "corrupt" in doc.error.lower()
    assert llm.calls == 0


def test_encrypted_pdf_fails(clean_db, llm):
    doc = upload(clean_db, "locked.pdf", make_encrypted_pdf())
    assert doc.status == "failed" and doc.error == "encrypted PDF"


def test_corrupt_on_upload_is_recorded_as_failed(clean_db, llm):
    doc = upload(clean_db, "virus.pdf", b"MZ\x90\x00" + b"\x00" * 300)
    assert doc.status == "failed" and doc.error == "content does not match extension"


def test_llm_failure_marks_dead(clean_db, llm):
    llm.fail = True
    doc = upload(clean_db, "inv.pdf", make_text_pdf([INVOICE_TEXT]))
    assert doc.status == "failed" and "timed out" in doc.error
    assert [j.status for j in doc.jobs if j.stage == "finalize"] == ["dead"]


def test_reprocess_after_failure(clean_db, llm):
    llm.fail = True
    doc = upload(clean_db, "inv.pdf", make_text_pdf([INVOICE_TEXT]))
    llm.fail = False
    pipeline.reprocess(clean_db, doc.id)
    clean_db.expire_all()
    doc = clean_db.get(Document, doc.id)
    assert doc.status == "completed" and len(invoices(clean_db, doc)) == 1 and doc.error is None
    pipeline.reprocess(clean_db, doc.id)  # again: still exactly one invoice
    assert len(invoices(clean_db, clean_db.get(Document, doc.id))) == 1


def test_too_many_pages(clean_db, llm, monkeypatch):
    monkeypatch.setattr(get_settings(), "max_pages", 3)
    doc = upload(clean_db, "big.pdf", make_text_pdf(["p"] * 5))
    assert doc.status == "failed" and doc.error == "too many pages (5 > 3)"


def test_duplicate_upload_returns_existing(clean_db, llm):
    data = make_text_pdf([INVOICE_TEXT])
    first, created1 = pipeline.create_document(clean_db, "a.pdf", data)
    second, created2 = pipeline.create_document(clean_db, "copy.pdf", data)
    assert created1 and not created2 and first.id == second.id


def test_cross_document_mismatch_flags_both(clean_db, llm):
    pdf_doc = upload(clean_db, "inv.pdf", make_text_pdf([INVOICE_TEXT]))
    rows = [r[:] for r in SHEET_ROWS[:3]]
    for r in rows[1:]:
        r[10] = 125  # Excel export says total 125, the PDF says 120
    xl_doc = upload(clean_db, "erp.xlsx", make_xlsx({"AP": rows}))
    clean_db.expire_all()
    for d in (pdf_doc, xl_doc):
        codes = [e.code for i in invoices(clean_db, d) for e in i.validation_errors]
        assert "CROSS_DOC_MISMATCH" in codes
        assert clean_db.get(Document, d.id).status == "needs_review"


def test_page_jobs_recorded(clean_db, llm):
    doc = upload(clean_db, "two.pdf", make_text_pdf([INVOICE_TEXT, "page two"]))
    page_jobs = clean_db.scalars(select(ProcessingJob).where(ProcessingJob.document_id == doc.id,
                                                             ProcessingJob.stage == "page")).all()
    assert sorted(j.page_no for j in page_jobs) == [1, 2] and {j.status for j in page_jobs} == {"succeeded"}


def test_one_unreadable_page_does_not_fail_document(clean_db, llm, monkeypatch):
    from app.ingest import pdf as pdf_ingest
    from app.ingest.types import CorruptFileError
    real = pdf_ingest.extract_page

    def flaky(data, page_no):
        if page_no == 2:
            raise CorruptFileError("corrupt PDF: page 2 cannot be read")
        return real(data, page_no)
    monkeypatch.setattr(pdf_ingest, "extract_page", flaky)
    doc = upload(clean_db, "partly.pdf", make_text_pdf([INVOICE_TEXT, "x", "y"]))
    assert doc.status == "completed"
    page2 = next(j for j in doc.jobs if j.page_no == 2)
    assert page2.status == "failed" and "page 2" in page2.error
