import pymupdf
import pytest

from app.ingest import pdf
from app.ingest.types import CorruptFileError, EncryptedFileError
from tests.factories import INVOICE_TEXT, make_encrypted_pdf, make_scanned_pdf, make_text_pdf


def test_text_pdf_uses_text_layer():
    page, image = pdf.extract_page(make_text_pdf([INVOICE_TEXT]), 1)
    assert page.method == "text"
    assert "INV-1001" in page.text
    assert image is None


def test_scanned_pdf_uses_ocr():
    page, image = pdf.extract_page(make_scanned_pdf([INVOICE_TEXT]), 1)
    assert page.method == "ocr"
    assert "INV-1001" in page.text
    assert page.ocr_confidence > 0.5
    assert image[:4] == b"\x89PNG"


def test_cid_garbage_falls_back_to_ocr(monkeypatch):
    monkeypatch.setattr(pymupdf.Page, "get_text", lambda self, *a, **k: "(cid:12)" * 80)
    page, _ = pdf.extract_page(make_scanned_pdf([INVOICE_TEXT]), 1)
    assert page.method == "ocr"


def test_ligatures_normalized(monkeypatch):
    monkeypatch.setattr(pymupdf.Page, "get_text", lambda self, *a, **k: "Hauﬀer GmbH " * 10)
    page, _ = pdf.extract_page(make_text_pdf(["x"]), 1)
    assert "Hauffer GmbH" in page.text


def test_encrypted_pdf():
    with pytest.raises(EncryptedFileError, match="encrypted PDF"):
        pdf.page_count(make_encrypted_pdf())


def test_truncated_pdf():
    with pytest.raises(CorruptFileError):
        pdf.page_count(make_text_pdf([INVOICE_TEXT])[:200])


def test_page_count_multi():
    assert pdf.page_count(make_text_pdf(["a", "b", "c", "d", "e"])) == 5


def test_page_out_of_range():
    with pytest.raises(CorruptFileError):
        pdf.extract_page(make_text_pdf(["a"]), 2)
