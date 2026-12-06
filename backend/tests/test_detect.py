import io
import zipfile

import pytest

from app.ingest.detect import detect_type
from app.ingest.types import CorruptFileError, FileType, UnsupportedFileError
from tests.factories import (INVOICE_TEXT, make_csv, make_image, make_multipage_tiff, make_text_pdf, make_xls,
                             make_xlsx)


@pytest.mark.parametrize("name,data,expected", [
    ("a.pdf", lambda: make_text_pdf(["hi"]), FileType.PDF),
    ("a.jpg", lambda: make_image("hi", "JPEG"), FileType.JPG),
    ("a.jpeg", lambda: make_image("hi", "JPEG"), FileType.JPG),
    ("a.png", lambda: make_image("hi", "PNG"), FileType.PNG),
    ("a.tiff", lambda: make_multipage_tiff(["a", "b"]), FileType.TIFF),
    ("a.tif", lambda: make_multipage_tiff(["a"]), FileType.TIFF),
    ("a.xlsx", lambda: make_xlsx({"S": [["a", "b"]]}), FileType.XLSX),
    ("a.xls", lambda: make_xls([["a", "b"]]), FileType.XLS),
    ("a.csv", lambda: make_csv([["a", "b"], ["1", "2"]]), FileType.CSV),
    ("a.CSV", lambda: make_csv([["Müller", "1,5"]], ";", "cp1252"), FileType.CSV),
])
def test_detect_each_type(name, data, expected):
    assert detect_type(data(), name) == expected


def test_detect_magic_wins_within_family():
    # a JPEG saved with a .png name is still an image we can read
    assert detect_type(make_image("hi", "JPEG"), "scan.png") == FileType.JPG


def test_detect_empty_raises():
    with pytest.raises(CorruptFileError, match="empty file"):
        detect_type(b"", "a.pdf")


def test_detect_renamed_exe():
    with pytest.raises(CorruptFileError, match="content does not match extension"):
        detect_type(b"MZ\x90\x00" + b"\x00" * 200, "x.pdf")


def test_detect_binary_csv():
    with pytest.raises(CorruptFileError, match="content does not match extension"):
        detect_type(b"\x00\x01\x02\xff" * 100, "x.csv")


def test_detect_unknown():
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("word/document.xml", "<w/>")
    with pytest.raises(UnsupportedFileError):
        detect_type(buf.getvalue(), "a.docx")


def test_unsupported_extension_is_rejected_even_if_content_is_readable():
    # a workbook renamed to .docx: the user sent a file type we do not take
    with pytest.raises(UnsupportedFileError):
        detect_type(make_xlsx({"S": [["a", "b"]]}), "a.docx")


def test_no_extension_falls_back_to_content():
    assert detect_type(make_xlsx({"S": [["a", "b"]]}), "upload") == FileType.XLSX


def test_detect_truncated_xlsx_is_still_xlsx():
    # the spreadsheet parser reports it as unreadable, not the type detector
    data = make_xlsx({"S": [["a", "b"]]})
    assert detect_type(data[: len(data) // 2], "a.xlsx") == FileType.XLSX


def test_detect_pdf_with_leading_junk():
    assert detect_type(b"\r\n\r\n" + make_text_pdf([INVOICE_TEXT]), "a.pdf") == FileType.PDF
