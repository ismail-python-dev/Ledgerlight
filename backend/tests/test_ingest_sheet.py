import io
import zipfile

import pytest

from app.ingest import sheet
from app.ingest.types import CorruptFileError, FileType
from tests.factories import make_csv, make_xls, make_xlsx


def test_xlsx_multiple_sheets():
    data = make_xlsx({
        "Jan": [["Accounts payable export"], [], ["Invoice No", "Total"], ["A-1", 10.5], [None, None], ["A-2", 20]],
        "Feb": [["Invoice No", "Total"], ["B-1", 3]],
    })
    tables = sheet.parse_spreadsheet(data, FileType.XLSX)
    assert [t.sheet for t in tables] == ["Jan", "Feb"]
    assert tables[0].header == ["Invoice No", "Total"]
    assert tables[0].rows == [["A-1", "10.5"], ["A-2", "20"]]


def test_xlsx_skips_empty_sheet():
    tables = sheet.parse_spreadsheet(make_xlsx({"Data": [["a", "b"], ["1", "2"]], "Empty": []}), FileType.XLSX)
    assert [t.sheet for t in tables] == ["Data"]


def test_xls():
    tables = sheet.parse_spreadsheet(make_xls([["Invoice No", "Total"], ["X-1", 99.0]]), FileType.XLS)
    assert tables[0].rows == [["X-1", "99"]]


def test_csv_semicolon_cp1252():
    data = "Lieferant;Betrag\nMüller GmbH;1.234,50\n".encode("cp1252")
    t = sheet.parse_spreadsheet(data, FileType.CSV)[0]
    assert t.header == ["Lieferant", "Betrag"]
    assert t.rows == [["Müller GmbH", "1.234,50"]]


def test_csv_utf8_bom_comma():
    data = b"\xef\xbb\xbf" + make_csv([["Invoice No", "Supplier"], ["1", "Café"]])
    t = sheet.parse_spreadsheet(data, FileType.CSV)[0]
    assert t.header == ["Invoice No", "Supplier"]
    assert t.rows == [["1", "Café"]]


def test_corrupt_xlsx():
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("xl/workbook.xml", b"\x00garbage")
    with pytest.raises(CorruptFileError, match="unreadable spreadsheet"):
        sheet.parse_spreadsheet(buf.getvalue(), FileType.XLSX)


def test_table_to_text():
    t = sheet.TableData("S", ["a", "b"], [["1", "2"]])
    assert sheet.table_to_text(t) == "Sheet: S\na | b\n1 | 2"
