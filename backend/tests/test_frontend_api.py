"""API additions the web app relies on (frontend plan tasks 1-3)."""
import pytest
from fastapi.testclient import TestClient

from app.config import get_settings
from tests.factories import (INVOICE_TEXT, SHEET_ROWS, make_encrypted_pdf, make_scanned_pdf, make_text_pdf,
                             make_xlsx)

H = {"X-API-Key": "test-key"}


@pytest.fixture
def client(clean_db, llm):
    from app.api.deps import limiter
    from app.api.main import app
    limiter.reset()
    with TestClient(app) as c:
        yield c


def upload(client, name, data):
    r = client.post("/api/documents", headers=H, files=[("files", (name, data))])
    assert r.status_code == 202, r.text
    return r.json()[0]


def status(client, doc_id):
    return client.get(f"/api/documents/{doc_id}/status", headers=H).json()


# ---- Task 1: status details and error codes ------------------------------------------------
def test_status_stage_done(client):
    doc = upload(client, "a.pdf", make_text_pdf([INVOICE_TEXT]))
    s = status(client, doc["id"])
    assert s["stage"] == "done" and s["invoices_total"] == s["invoices_done"] == 1
    assert s["ocr_pages"] == 0 and s["sheet_count"] is None and s["error_code"] is None


def test_status_ocr_pages(client):
    s = status(client, upload(client, "scan.pdf", make_scanned_pdf([INVOICE_TEXT]))["id"])
    assert s["ocr_pages"] == 1


def test_status_sheet_count(client):
    s = status(client, upload(client, "x.xlsx", make_xlsx({"A": SHEET_ROWS, "B": SHEET_ROWS[:2]}))["id"])
    assert s["sheet_count"] == 2 and s["stage"] == "done"


def test_status_failed_stage(client):
    s = status(client, upload(client, "locked.pdf", make_encrypted_pdf())["id"])
    assert s["stage"] == "failed" and s["error_code"] == "encrypted"


@pytest.mark.parametrize("name,data,code", [
    ("locked.pdf", make_encrypted_pdf(), "encrypted"),
    ("empty.pdf", b"", "empty"),
    ("virus.pdf", b"MZ\x90\x00" + b"\x00" * 200, "type_mismatch"),
    ("broken.png", b"\x89PNG" + b"0" * 50, "unreadable_image"),
    ("bad.csv", b"\x00\x01\x02" * 50, "type_mismatch"),
])
def test_error_codes(client, name, data, code):
    doc = upload(client, name, data)
    assert status(client, doc["id"])["error_code"] == code


def test_error_code_too_many_pages(client, monkeypatch):
    monkeypatch.setattr(get_settings(), "max_pages", 3)
    doc = upload(client, "big.pdf", make_text_pdf(["p"] * 5))
    assert status(client, doc["id"])["error_code"] == "too_many_pages"


def test_error_code_unreadable_spreadsheet(client):
    import io
    import zipfile
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("xl/workbook.xml", b"\x00garbage")
    doc = upload(client, "broken.xlsx", buf.getvalue())
    assert status(client, doc["id"])["error_code"] == "unreadable_spreadsheet"
