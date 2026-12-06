import threading

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app import pipeline
from app.config import get_settings
from app.db import SessionLocal
from app.models import Correction, Document
from tests.factories import INVOICE_TEXT, SHEET_ROWS, make_csv, make_image, make_text_pdf

H = {"X-API-Key": "test-key"}


@pytest.fixture
def client(clean_db, llm):
    from app.api.deps import limiter
    from app.api.main import app
    limiter.reset()  # counters live in Redis and would leak between tests
    with TestClient(app) as c:
        yield c


def post(client, *files):
    return client.post("/api/documents", headers=H,
                       files=[("files", (name, data, "application/octet-stream")) for name, data in files])


def first_invoice_id(client, doc_id):
    return client.get(f"/api/documents/{doc_id}", headers=H).json()["invoices"][0]["id"]


def test_requires_api_key(client):
    assert client.get("/api/documents").status_code == 401
    assert client.get("/api/documents", headers={"X-API-Key": "wrong"}).status_code == 401


def test_upload_multiple_and_status(client):
    csv_rows = [[str(c) for c in r] for r in SHEET_ROWS]
    r = post(client, ("a.pdf", make_text_pdf([INVOICE_TEXT])), ("b.png", make_image(INVOICE_TEXT.replace("INV-1001", "INV-2001"))),
             ("c.csv", make_csv(csv_rows).replace(b"INV-100", b"INV-300")))
    assert r.status_code == 202
    items = r.json()
    assert len(items) == 3 and all(i["id"] for i in items)
    for i in items:
        s = client.get(f"/api/documents/{i['id']}/status", headers=H).json()
        assert s["status"] in ("completed", "needs_review"), s
        assert s["pages_done"] == s["pages_total"] >= 1
    listing = client.get("/api/documents", headers=H).json()
    assert listing["total"] == 3


def test_upload_unsupported_415(client):
    r = post(client, ("notes.docx", b"PK\x03\x04whatever"))
    assert r.status_code == 415


def test_mixed_batch_reports_rejected_file(client):
    r = post(client, ("a.pdf", make_text_pdf([INVOICE_TEXT])), ("notes.docx", b"PK\x03\x04whatever"))
    assert r.status_code == 202
    assert [i["status"] for i in r.json()] == ["completed", "rejected"]


def test_upload_too_large_413(client, monkeypatch):
    monkeypatch.setattr(get_settings(), "max_upload_mb", 1)
    r = post(client, ("big.pdf", b"%PDF-1.7\n" + b"0" * (2 * 1024 * 1024)))
    assert r.status_code == 413


def test_upload_corrupt_reports_failed(client):
    r = post(client, ("virus.pdf", b"MZ\x90\x00" + b"\x00" * 100))
    assert r.status_code == 202
    assert r.json()[0]["status"] == "failed" and r.json()[0]["error"] == "content does not match extension"


def test_upload_same_file_twice(client):
    data = make_text_pdf([INVOICE_TEXT])
    a = post(client, ("a.pdf", data)).json()[0]
    b = post(client, ("again.pdf", data)).json()[0]
    assert b["id"] == a["id"] and b["duplicate_of"] == a["id"]
    with SessionLocal() as s:
        assert s.scalar(select(func.count(Document.id))) == 1


def test_concurrent_same_file_creates_one_row(clean_db, llm):
    data = make_text_pdf([INVOICE_TEXT])
    barrier, ids = threading.Barrier(2), []

    def worker():
        with SessionLocal() as s:
            barrier.wait()
            ids.append(pipeline.create_document(s, "x.pdf", data)[0].id)
    threads = [threading.Thread(target=worker) for _ in range(2)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert len(set(ids)) == 1


def test_get_invoice_and_patch(client):
    doc = post(client, ("a.pdf", make_text_pdf([INVOICE_TEXT]))).json()[0]
    inv_id = first_invoice_id(client, doc["id"])
    inv = client.get(f"/api/invoices/{inv_id}", headers=H).json()
    assert inv["invoice_number"] == "INV-1001" and inv["total"] == "120.00" and len(inv["line_items"]) == 2

    r = client.patch(f"/api/invoices/{inv_id}", headers=H, json={"fields": {"total": "125"}, "corrected_by": "qa"})
    assert r.status_code == 200
    body = r.json()
    assert body["total"] == "125.00" and body["needs_review"] is True
    assert "TOTAL_MISMATCH" in [e["code"] for e in body["validation_errors"]]
    assert body["field_confidence"]["total"] == 1.0
    assert [(c["field"], c["old_value"], c["new_value"]) for c in body["corrections"]] == [("total", "120.00", "125.00")]
    assert client.get(f"/api/documents/{doc['id']}/status", headers=H).json()["status"] == "needs_review"

    body = client.patch(f"/api/invoices/{inv_id}", headers=H,
                        json={"fields": {"total": "120"}, "corrected_by": "qa"}).json()
    assert body["validation_errors"] == [] and body["needs_review"] is False
    with SessionLocal() as s:
        assert s.scalar(select(func.count(Correction.id))) == 2


def test_patch_bad_value_422(client):
    doc = post(client, ("a.pdf", make_text_pdf([INVOICE_TEXT]))).json()[0]
    inv_id = first_invoice_id(client, doc["id"])
    for bad in ({"invoice_date": "not a date"}, {"total": "abc"}, {"nonexistent": "x"}):
        r = client.patch(f"/api/invoices/{inv_id}", headers=H, json={"fields": bad, "corrected_by": "qa"})
        assert r.status_code == 422, bad


def test_patch_line_items(client):
    doc = post(client, ("a.pdf", make_text_pdf([INVOICE_TEXT]))).json()[0]
    inv_id = first_invoice_id(client, doc["id"])
    body = client.patch(f"/api/invoices/{inv_id}", headers=H, json={
        "line_items": [{"description": "Widget", "quantity": 2, "unit_price": 50, "amount": 100}],
        "corrected_by": "qa"}).json()
    assert len(body["line_items"]) == 1 and body["validation_errors"] == []


def test_search_endpoint(client):
    post(client, ("a.pdf", make_text_pdf([INVOICE_TEXT])))
    for mode in ("keyword", "semantic", "hybrid"):
        hits = client.get("/api/search", headers=H, params={"q": "acme", "mode": mode}).json()
        assert hits and hits[0]["supplier_name"] == "Acme Supplies Ltd", mode
    assert client.get("/api/search", headers=H, params={"currency": "USD"}).json() == []


def test_get_page_and_file(client):
    data = make_text_pdf([INVOICE_TEXT])
    doc = post(client, ("a.pdf", data)).json()[0]
    page = client.get(f"/api/documents/{doc['id']}/pages/1", headers=H).json()
    assert "INV-1001" in page["text"] and page["method"] == "text"
    f = client.get(f"/api/documents/{doc['id']}/file", headers=H)
    assert f.content == data and f.headers["content-type"] == "application/pdf"
    assert client.get(f"/api/documents/{doc['id']}/pages/9", headers=H).status_code == 404
    assert client.get("/api/documents/999999", headers=H).status_code == 404


def test_reprocess_endpoint(client, llm):
    llm.fail = True
    doc = post(client, ("a.pdf", make_text_pdf([INVOICE_TEXT]))).json()[0]
    assert doc["status"] == "needs_review"  # placeholder invoice flagged EXTRACTION_FAILED
    failed = client.get("/api/jobs", headers=H, params={"status": "dead"}).json()
    assert failed and failed[0]["document_id"] == doc["id"] and failed[0]["filename"] == "a.pdf"
    llm.fail = False
    r = client.post(f"/api/documents/{doc['id']}/reprocess", headers=H)
    assert r.status_code == 202
    assert client.get(f"/api/documents/{doc['id']}/status", headers=H).json()["status"] == "completed"


def test_health_ok(client):
    r = client.get("/health")
    assert r.status_code == 200 and r.json()["status"] == "ok"


def test_metrics_exposed(client):
    client.get("/health")
    r = client.get("/metrics")
    assert r.status_code == 200 and "http_requests_total" in r.text


def test_request_id_header(client):
    assert client.get("/health").headers.get("x-request-id")


def test_rate_limit_uploads(client):
    codes = [post(client, ("n.docx", b"PKx")).status_code for _ in range(121)]
    assert codes[:120] == [415] * 120 and codes[120] == 429  # 120 uploads a minute per key


def test_status_after_reprocess_counts_only_the_new_run(client, monkeypatch):
    from app import tasks
    doc = post(client, ("two.pdf", make_text_pdf([INVOICE_TEXT, "page two"]))).json()[0]
    assert client.get(f"/api/documents/{doc['id']}/status", headers=H).json()["pages_done"] == 2
    monkeypatch.setattr(tasks.process_document, "delay", lambda *a, **k: None)  # stays queued
    client.post(f"/api/documents/{doc['id']}/reprocess", headers=H)
    s = client.get(f"/api/documents/{doc['id']}/status", headers=H).json()
    assert s["status"] == "queued" and s["pages_done"] == 0
