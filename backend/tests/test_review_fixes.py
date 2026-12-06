"""Regression tests for the final whole-branch review findings (C1, I1-I8)."""
import inspect
import io
import json
import re
import threading
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy import select, update

from app import pipeline, tasks
from app.config import get_settings
from app.extract.llm import LLMClient
from app.extract.schema import InvoiceFields, parse_amount
from app.ingest import image as image_ingest
from app.ingest.sheet import parse_spreadsheet
from app.ingest.types import CorruptFileError, FileType
from app.models import Document, Invoice, ProcessingJob
from tests.factories import INVOICE_FIELDS, INVOICE_TEXT, SHEET_ROWS, make_text_pdf, make_xlsx

H = {"X-API-Key": "test-key"}


def use_llm(monkeypatch, transport):
    monkeypatch.setattr(pipeline, "make_llm_client",
                        lambda: LLMClient(get_settings(), transport=transport, mode="live", sleep=lambda s: None))


def answer(messages, **override):
    m = re.search(r"Invoice No:\s*(\S+)", messages[-1]["content"])
    return json.dumps({**INVOICE_FIELDS, "invoice_number": m.group(1) if m else None, **override})


def three_invoice_pdf(prefix=""):
    return make_text_pdf([INVOICE_TEXT.replace("INV-1001", f"{prefix}{n}") for n in ("A-1", "B-2", "C-3")])


def upload(session, name, data):
    doc, created = pipeline.create_document(session, name, data)
    if created and doc.status == "queued":
        tasks.process_document.delay(doc.id)
    session.expire_all()
    return session.get(Document, doc.id)


def invs(session, doc):
    return session.scalars(select(Invoice).where(Invoice.document_id == doc.id).order_by(Invoice.page_start)).all()


# ---- C1: per-invoice extraction is resumable --------------------------------------------------
def test_retry_does_not_redo_completed_invoices(clean_db, monkeypatch):
    calls, c_failures = [], [0]

    def transport(messages):
        calls.append(1)
        if "C-3" in messages[-1]["content"] and c_failures[0] < 3:  # exhaust the client's 3 attempts once
            c_failures[0] += 1
            raise TimeoutError("slow")
        return answer(messages)
    use_llm(monkeypatch, transport)
    doc = upload(clean_db, "three.pdf", three_invoice_pdf())
    assert [i.invoice_number for i in invs(clean_db, doc)] == ["A-1", "B-2", "C-3"]
    assert len(calls) == 2 + 4  # A, B once; C: 3 failed attempts + 1 retry — A and B are not re-extracted


def test_celery_limits_configured():
    assert tasks.celery_app.conf.broker_transport_options["visibility_timeout"] >= 7200
    for t in (tasks.process_document, tasks.ingest_page_task, tasks.extract_segment_task, tasks.link_task,
              tasks.index_task):
        assert t.soft_time_limit and t.time_limit and t.time_limit < 7200


# ---- I1: stuck documents ---------------------------------------------------------------------
@pytest.fixture
def client(clean_db, llm):
    from app.api.deps import limiter
    from app.api.main import app
    limiter.reset()
    with TestClient(app) as c:
        yield c


def test_enqueue_failure_marks_document_failed(client, monkeypatch):
    def broken(*a, **k):
        raise ConnectionError("redis down")
    monkeypatch.setattr(tasks.process_document, "delay", broken)
    r = client.post("/api/documents", headers=H, files=[("files", ("a.pdf", make_text_pdf([INVOICE_TEXT])))])
    item = r.json()[0]
    assert item["status"] == "failed" and "queue" in item["error"]


def test_stale_queued_document_can_be_reprocessed(client, clean_db):
    doc, _ = pipeline.create_document(clean_db, "a.pdf", make_text_pdf([INVOICE_TEXT]))
    clean_db.execute(update(Document).where(Document.id == doc.id)
                     .values(updated_at=datetime.now(timezone.utc) - timedelta(hours=2)))
    clean_db.commit()
    assert client.post(f"/api/documents/{doc.id}/reprocess", headers=H).status_code == 202
    assert client.get(f"/api/documents/{doc.id}/status", headers=H).json()["status"] == "completed"


def test_fresh_queued_document_still_conflicts(client, clean_db):
    doc, _ = pipeline.create_document(clean_db, "a.pdf", make_text_pdf([INVOICE_TEXT]))
    assert client.post(f"/api/documents/{doc.id}/reprocess", headers=H).status_code == 409


def test_redelivery_cap_fails_document(clean_db, llm):
    doc, _ = pipeline.create_document(clean_db, "a.pdf", make_text_pdf([INVOICE_TEXT]))
    clean_db.add(ProcessingJob(document_id=doc.id, stage="ingest", status="running", attempts=6))
    clean_db.commit()
    tasks.process_document.delay(doc.id)
    clean_db.expire_all()
    d = clean_db.get(Document, doc.id)
    assert d.status == "failed" and "gave up" in d.error


def test_tesseract_timeout_is_a_page_failure(monkeypatch):
    def hang(*a, **k):
        raise RuntimeError("Tesseract process timeout")
    monkeypatch.setattr(image_ingest.pytesseract, "image_to_data", hang)
    with pytest.raises(CorruptFileError, match="OCR timed out"):
        image_ingest.ocr_image(Image.new("L", (100, 100), 255))


# ---- I2: concurrent documents still cross-check -------------------------------------------------
def test_concurrent_documents_detect_each_other(clean_db, monkeypatch):
    barrier = threading.Barrier(2, timeout=20)

    def transport(messages):
        barrier.wait()  # both extractions are in flight before either is linked
        total = "125.00" if "TOTAL-125" in messages[-1]["content"] else "120.00"
        return answer(messages, total=total)
    use_llm(monkeypatch, transport)
    a, _ = pipeline.create_document(clean_db, "a.pdf", make_text_pdf([INVOICE_TEXT]))
    b, _ = pipeline.create_document(clean_db, "b.pdf", make_text_pdf([INVOICE_TEXT + "\nTOTAL-125"]))
    threads = [threading.Thread(target=tasks.process_document.delay, args=(d.id,)) for d in (a, b)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    clean_db.expire_all()
    for d in (a, b):
        codes = [e.code for i in invs(clean_db, d) for e in i.validation_errors]
        assert "CROSS_DOC_MISMATCH" in codes, (d.filename, codes)


# ---- I3: a correction re-embeds only the invoice summary ----------------------------------------
def test_patch_reembeds_only_summary(client, monkeypatch, fake_embed):
    r = client.post("/api/documents", headers=H, files=[("files", ("a.pdf", make_text_pdf([INVOICE_TEXT] * 3)))])
    doc_id = r.json()[0]["id"]
    inv_id = client.get(f"/api/documents/{doc_id}", headers=H).json()["invoices"][0]["id"]
    embedded = []
    monkeypatch.setattr("app.search.embed.embed_texts", lambda texts: embedded.extend(texts) or fake_embed(texts))
    client.patch(f"/api/invoices/{inv_id}", headers=H, json={"fields": {"customer_name": "Initech"},
                                                              "corrected_by": "qa"})
    assert len(embedded) == 1 and "Initech" in embedded[0]
    hits = client.get("/api/search", headers=H, params={"q": "initech", "mode": "semantic"}).json()
    assert hits and hits[0]["invoice_id"] == inv_id


# ---- I4: typed spreadsheet numbers keep their value ---------------------------------------------
def test_three_decimal_cells_are_not_thousands():
    rows = [["Invoice No", "Supplier", "Description", "Qty", "Unit Price", "Amount"],
            ["INV-1", "Acme", "Fuel", 1.125, 0.125, 1.0], ["INV-1", "Acme", "Big", 1e16, 2.5, 3.0]]
    t = parse_spreadsheet(make_xlsx({"S": rows}), FileType.XLSX)[0]
    from app.extract.sheet_mapper import map_table
    li = map_table(t)[0].line_items
    assert li[0].quantity == Decimal("1.125") and li[0].unit_price == Decimal("0.125")
    assert t.rows[1][3] == "10000000000000000"


def test_zero_integer_part_is_decimal():
    assert parse_amount("0.125") == Decimal("0.13") and parse_amount("1.125") == Decimal("1125.00")


# ---- I5: one bad value / one bad invoice does not sink the document ------------------------------
def test_out_of_range_values_become_null():
    f = InvoiceFields.model_validate({"total": 1e17, "invoice_number": "X" * 300, "supplier_name": "S" * 900,
                                      "line_items": [{"quantity": 1e15, "amount": "1e20"}]})
    assert f.total is None and len(f.invoice_number) == 128 and len(f.supplier_name) == 512
    assert f.line_items[0].quantity is None and f.line_items[0].amount is None


def test_huge_total_does_not_fail_document(clean_db, monkeypatch):
    use_llm(monkeypatch, lambda m: answer(m, total=1e17) if "B-2" in m[-1]["content"] else answer(m))
    doc = upload(clean_db, "three.pdf", three_invoice_pdf())
    assert doc.status == "needs_review" and len(invs(clean_db, doc)) == 3


def test_one_failed_invoice_keeps_the_others(clean_db, monkeypatch):
    def transport(messages):
        if "B-2" in messages[-1]["content"]:
            raise TimeoutError("model timed out")
        return answer(messages)
    use_llm(monkeypatch, transport)
    doc = upload(clean_db, "three.pdf", three_invoice_pdf())
    rows = invs(clean_db, doc)
    assert doc.status == "needs_review" and [i.invoice_number for i in rows] == ["A-1", None, "C-3"]
    failed = rows[1]
    assert failed.needs_review and "EXTRACTION_FAILED" in [e.code for e in failed.validation_errors]
    assert any("timed out" in e.message for e in failed.validation_errors)


# ---- I6: multi-page TIFF is bounded --------------------------------------------------------------
def test_tiff_frame_limit(monkeypatch):
    from tests.factories import make_multipage_tiff
    monkeypatch.setattr(get_settings(), "max_pages", 2)
    with pytest.raises(CorruptFileError, match=r"too many pages \(3 > 2\)"):
        image_ingest.extract_image(make_multipage_tiff(["a", "b", "c"]))


# ---- I7: upload does not block the event loop; total request size capped ---------------------------
def test_upload_handler_runs_in_threadpool():
    from app.api import routes_documents
    assert not inspect.iscoroutinefunction(inspect.unwrap(routes_documents.upload))


def test_total_request_size_cap(client, monkeypatch):
    monkeypatch.setattr(get_settings(), "max_request_mb", 1)
    part = b"%PDF-1.7\n" + b"0" * 600_000
    r = client.post("/api/documents", headers=H, files=[("files", ("a.pdf", part)), ("files", ("b.pdf", part + b"1"))])
    assert r.status_code == 413


# ---- I8: truncated / very long segments are flagged ------------------------------------------------
def test_truncated_segment_flagged(clean_db, monkeypatch):
    use_llm(monkeypatch, answer)
    long_page = INVOICE_TEXT + ("filler line of text that keeps going\n" * 60)
    doc = upload(clean_db, "long.pdf", make_text_pdf([long_page] + [f"page {n}\n" + "x " * 1500 for n in range(30)]))
    [inv] = invs(clean_db, doc)
    codes = {e.code for e in inv.validation_errors}
    assert {"SEGMENT_TRUNCATED", "LONG_SEGMENT"} & codes and inv.needs_review and doc.status == "needs_review"
