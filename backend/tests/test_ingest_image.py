import pytest

from app.ingest import image
from app.ingest.types import CorruptFileError
from tests.factories import INVOICE_TEXT, make_image, make_multipage_tiff


def test_png_ocr():
    pages = image.extract_image(make_image(INVOICE_TEXT))
    assert len(pages) == 1 and pages[0].method == "ocr"
    assert "Acme Supplies" in pages[0].text


def test_noisy_jpg_ocr():
    pages = image.extract_image(make_image(INVOICE_TEXT, "JPEG", noise=True))
    assert "INV-1001" in pages[0].text


def test_multipage_tiff():
    pages = image.extract_image(make_multipage_tiff([INVOICE_TEXT, "Page two text Globex"]))
    assert [p.page_no for p in pages] == [1, 2]
    assert "Globex" in pages[1].text


def test_corrupt_image():
    with pytest.raises(CorruptFileError, match="unreadable image"):
        image.extract_image(b"\x89PNG" + b"0" * 50)


def test_truncated_image():
    data = make_image(INVOICE_TEXT)
    with pytest.raises(CorruptFileError, match="unreadable image"):
        image.extract_image(data[: len(data) // 4])
