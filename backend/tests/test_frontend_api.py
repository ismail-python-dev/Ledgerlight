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


# ---- Task 2: issue summaries, related invoices, sort, stats, rate limit ---------------------
def detail(client, doc_id):
    return client.get(f"/api/documents/{doc_id}", headers=H).json()


def test_document_detail_issue_summary(client):
    doc = upload(client, "a.pdf", make_text_pdf([INVOICE_TEXT]))
    inv = detail(client, doc["id"])["invoices"][0]
    assert inv["issue_count"] == 0 and inv["error_count"] == 0 and inv["top_issue"] is None
    client.patch(f"/api/invoices/{inv['id']}", headers=H, json={"fields": {"total": "125"}, "corrected_by": "qa"})
    inv = detail(client, doc["id"])["invoices"][0]
    assert inv["error_count"] >= 1 and "subtotal" in inv["top_issue"].lower()


def test_cross_issue_links_related(client):
    pdf = upload(client, "inv.pdf", make_text_pdf([INVOICE_TEXT]))
    rows = [r[:] for r in SHEET_ROWS[:3]]
    for r in rows[1:]:
        r[10] = 125
    xl = upload(client, "erp.xlsx", make_xlsx({"AP": rows}))
    pdf_inv = detail(client, pdf["id"])["invoices"][0]["id"]
    xl_inv = detail(client, xl["id"])["invoices"][0]["id"]
    for mine, other, other_doc in ((pdf_inv, xl_inv, xl["id"]), (xl_inv, pdf_inv, pdf["id"])):
        issues = client.get(f"/api/invoices/{mine}", headers=H).json()["validation_errors"]
        cross = [i for i in issues if i["code"] == "CROSS_DOC_MISMATCH"]
        assert cross and cross[0]["related_invoice_id"] == other and cross[0]["related_document_id"] == other_doc


def test_search_sort_newest(client):
    a = upload(client, "a.pdf", make_text_pdf([INVOICE_TEXT]))
    # b is uploaded later but carries an older invoice date: "newest" must follow upload order
    b = upload(client, "b.pdf", make_text_pdf([INVOICE_TEXT.replace("INV-1001", "INV-2002")
                                                .replace("2026-03-15", "2020-01-01")]))
    hits = client.get("/api/search", headers=H, params={"sort": "newest"}).json()
    assert [h["document_id"] for h in hits] == [b["id"], a["id"]]


def test_search_hit_top_issue(client):
    doc = upload(client, "a.pdf", make_text_pdf([INVOICE_TEXT]))
    inv = detail(client, doc["id"])["invoices"][0]["id"]
    client.patch(f"/api/invoices/{inv}", headers=H, json={"fields": {"total": "125"}, "corrected_by": "qa"})
    hit = client.get("/api/search", headers=H, params={"needs_review": "true"}).json()[0]
    assert "subtotal" in hit["top_issue"].lower()


def test_stats_counts(client):
    upload(client, "a.pdf", make_text_pdf([INVOICE_TEXT]))
    upload(client, "locked.pdf", make_encrypted_pdf())
    s = client.get("/api/stats", headers=H).json()
    assert s == {"documents": 2, "invoices": 1, "needs_review": 0, "failed": 1, "processing": 0}


def test_upload_limit_allows_one_request_per_file(client):
    codes = [client.post("/api/documents", headers=H, files=[("files", ("n.docx", b"PK\x03\x04x"))]).status_code
             for _ in range(30)]
    assert 429 not in codes


# ---- Task 3: rendered page images and sheet tables ------------------------------------------
def png_size(data: bytes) -> tuple[int, int]:
    import io
    from PIL import Image
    assert data[:4] == b"\x89PNG"
    return Image.open(io.BytesIO(data)).size


def test_page_image_pdf(client):
    doc = upload(client, "a.pdf", make_text_pdf([INVOICE_TEXT, "page two"]))
    r = client.get(f"/api/documents/{doc['id']}/pages/2/image", headers=H)
    assert r.status_code == 200 and r.headers["content-type"] == "image/png"
    assert png_size(r.content)[0] == 1200 and "max-age" in r.headers["cache-control"]


def test_page_image_width_param(client):
    doc = upload(client, "a.pdf", make_text_pdf([INVOICE_TEXT]))
    r = client.get(f"/api/documents/{doc['id']}/pages/1/image", headers=H, params={"width": 300})
    assert png_size(r.content)[0] == 300
    r = client.get(f"/api/documents/{doc['id']}/pages/1/image", headers=H, params={"width": 99999})
    assert png_size(r.content)[0] == 2000


def test_page_image_tiff_frame_2(client):
    from tests.factories import make_multipage_tiff
    doc = upload(client, "scan.tiff", make_multipage_tiff([INVOICE_TEXT, "second frame"]))
    r = client.get(f"/api/documents/{doc['id']}/pages/2/image", headers=H, params={"width": 400})
    assert r.status_code == 200 and png_size(r.content)[0] == 400


def test_page_image_cached(client, monkeypatch):
    from app.api import routes_documents
    doc = upload(client, "a.pdf", make_text_pdf([INVOICE_TEXT]))
    calls = []
    real = routes_documents.render_page

    def counting(*a, **k):
        calls.append(1)
        return real(*a, **k)
    monkeypatch.setattr(routes_documents, "render_page", counting)
    for _ in range(2):
        assert client.get(f"/api/documents/{doc['id']}/pages/1/image", headers=H, params={"width": 500}).status_code == 200
    assert len(calls) == 1


def test_page_image_out_of_range_404(client):
    doc = upload(client, "a.pdf", make_text_pdf([INVOICE_TEXT]))
    assert client.get(f"/api/documents/{doc['id']}/pages/5/image", headers=H).status_code == 404


def test_page_image_spreadsheet_404(client):
    doc = upload(client, "x.xlsx", make_xlsx({"A": SHEET_ROWS}))
    assert client.get(f"/api/documents/{doc['id']}/pages/1/image", headers=H).status_code == 404


def test_tables_xlsx(client):
    doc = upload(client, "x.xlsx", make_xlsx({"AP": SHEET_ROWS, "Second": [["Title only"], [], ["Invoice No", "Total"], ["Z-1", 5]]}))
    tables = client.get(f"/api/documents/{doc['id']}/tables", headers=H).json()
    assert [t["sheet"] for t in tables] == ["AP", "Second"]
    assert tables[1]["header"] == ["Invoice No", "Total"] and tables[1]["rows"] == [["Z-1", "5"]]


def test_tables_on_pdf_404(client):
    doc = upload(client, "a.pdf", make_text_pdf([INVOICE_TEXT]))
    assert client.get(f"/api/documents/{doc['id']}/tables", headers=H).status_code == 404


# ---- final review fixes ----------------------------------------------------------------------
def test_thumbnails_prerendered_during_processing(client):
    from app import storage
    from app.db import SessionLocal
    from app.models import Document
    doc = upload(client, "two.pdf", make_text_pdf([INVOICE_TEXT, "page two"]))
    with SessionLocal() as s:
        sha = s.get(Document, doc["id"]).sha256
    assert storage.exists(f"documents/{sha}/render/1-200.png") and storage.exists(f"documents/{sha}/render/2-200.png")


def test_uncached_renders_reuse_the_downloaded_original(client, monkeypatch):
    from app import storage
    from app.api import routes_documents
    doc = upload(client, "a.pdf", make_text_pdf([INVOICE_TEXT, "p2", "p3"]))
    routes_documents.original_bytes.cache_clear()
    calls = []
    real = storage.get_bytes
    monkeypatch.setattr(storage, "get_bytes", lambda key: calls.append(key) or real(key))
    for n in (1, 2, 3):
        assert client.get(f"/api/documents/{doc['id']}/pages/{n}/image", headers=H, params={"width": 777}).status_code == 200
    assert sum(1 for k in calls if k.endswith("/original")) == 1


def test_document_detail_query_count_is_bounded(client):
    from sqlalchemy import event
    from app.db import engine
    rows = [SHEET_ROWS[0]] + [[f"INV-{n}", "2026-03-15", "Acme Supplies Ltd", "Globex", "Widget", 1, 10, 10, 10, 2, 13, "GBP"]
                              for n in range(40)]
    doc = upload(client, "many.xlsx", make_xlsx({"AP": rows}))
    count = []
    listener = lambda *a, **k: count.append(1)  # noqa: E731
    event.listen(engine, "before_cursor_execute", listener)
    try:
        body = client.get(f"/api/documents/{doc['id']}", headers=H).json()
    finally:
        event.remove(engine, "before_cursor_execute", listener)
    assert len(body["invoices"]) == 40 and sum(i["error_count"] for i in body["invoices"]) == 40
    assert len(count) < 12, f"{len(count)} queries for one document detail"


def test_patch_errors_are_plain_language(client):
    doc = upload(client, "a.pdf", make_text_pdf([INVOICE_TEXT]))
    inv = detail(client, doc["id"])["invoices"][0]["id"]
    r = client.patch(f"/api/invoices/{inv}", headers=H, json={"fields": {"invoice_date": "not a date"}, "corrected_by": "qa"})
    assert r.status_code == 422 and r.json()["detail"] == "Invoice date: “not a date” is not a valid date"
    r = client.patch(f"/api/invoices/{inv}", headers=H, json={"fields": {"total": "abc"}, "corrected_by": "qa"})
    assert r.json()["detail"] == "Total: “abc” is not a valid amount"


def test_patch_rejects_bad_line_item_values_instead_of_dropping_them(client):
    doc = upload(client, "a.pdf", make_text_pdf([INVOICE_TEXT]))
    inv = detail(client, doc["id"])["invoices"][0]["id"]
    r = client.patch(f"/api/invoices/{inv}", headers=H, json={"line_items": [
        {"description": "Widget", "quantity": "2", "unit_price": "30", "amount": "60"},
        {"description": "Gadget", "quantity": "1", "unit_price": "40", "amount": "abc"}], "corrected_by": "qa"})
    assert r.status_code == 422 and r.json()["detail"] == "Line 2: amount “abc” is not a valid amount"
    assert len(client.get(f"/api/invoices/{inv}", headers=H).json()["line_items"]) == 2  # unchanged
