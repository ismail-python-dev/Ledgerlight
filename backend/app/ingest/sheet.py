"""Spreadsheets (XLSX, XLS, CSV) -> tables of strings, one per non-empty sheet."""
from __future__ import annotations

import csv
import io
from datetime import date, datetime
from decimal import Decimal

import openpyxl
import xlrd

from .text import clean_text
from .types import CorruptFileError, FileType, TableData

__all__ = ["parse_spreadsheet", "table_to_text", "TableData"]


def _cell(v) -> str:
    if v is None:
        return ""
    if isinstance(v, datetime):
        return v.date().isoformat() if v.time() == datetime.min.time() else v.isoformat(sep=" ")
    if isinstance(v, date):
        return v.isoformat()
    if isinstance(v, bool):
        return str(v)
    if isinstance(v, float):
        if v.is_integer():
            return str(int(v))
        text = format(Decimal(repr(v)), "f")  # no exponent: 1e16 -> "10000000000000000"
        # "1.125" would later read as thousands; a 4th decimal keeps a typed number unambiguous
        return text + "0" if len(text.rsplit(".", 1)[-1]) == 3 else text
    return clean_text(str(v))


def _is_number(s: str) -> bool:
    try:
        float(s.replace(",", ""))
        return True
    except ValueError:
        return False


def _to_table(name: str, raw_rows: list[list]) -> TableData | None:
    rows = [[_cell(v) for v in r] for r in raw_rows]
    rows = [r for r in rows if any(c for c in r)]
    if not rows:
        return None
    width = max(len(r) for r in rows)
    rows = [r + [""] * (width - len(r)) for r in rows]
    keep = [c for c in range(width) if any(r[c] for r in rows)]
    rows = [[r[c] for c in keep] for r in rows]
    header_idx = next((i for i, r in enumerate(rows)
                       if sum(1 for c in r if c and not _is_number(c)) >= 2), 0)
    return TableData(sheet=name, header=rows[header_idx], rows=rows[header_idx + 1:])


def _xlsx(data: bytes) -> list[tuple[str, list[list]]]:
    wb = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    return [(ws.title, [list(r) for r in ws.iter_rows(values_only=True)]) for ws in wb.worksheets]


def _xls(data: bytes) -> list[tuple[str, list[list]]]:
    book = xlrd.open_workbook(file_contents=data)
    out = []
    for sh in book.sheets():
        rows = []
        for r in range(sh.nrows):
            row = []
            for c in range(sh.ncols):
                cell = sh.cell(r, c)
                if cell.ctype == xlrd.XL_CELL_DATE:
                    row.append(xlrd.xldate_as_datetime(cell.value, book.datemode))
                elif cell.ctype in (xlrd.XL_CELL_EMPTY, xlrd.XL_CELL_BLANK):
                    row.append(None)
                else:
                    row.append(cell.value)
            rows.append(row)
        out.append((sh.name, rows))
    return out


def _csv(data: bytes) -> list[tuple[str, list[list]]]:
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = data.decode("cp1252", errors="replace")
    sample = text[:20000]
    try:
        delim = csv.Sniffer().sniff(sample, delimiters=",;\t|").delimiter
    except csv.Error:
        delim = max(",;\t|", key=sample.count)
    return [("csv", list(csv.reader(io.StringIO(text), delimiter=delim)))]


def parse_spreadsheet(data: bytes, ftype: FileType) -> list[TableData]:
    reader = {FileType.XLSX: _xlsx, FileType.XLS: _xls, FileType.CSV: _csv}[ftype]
    try:
        sheets = reader(data)
    except Exception as e:  # noqa: BLE001 - zip/xml/ole errors all mean the same to a user
        raise CorruptFileError("unreadable spreadsheet") from e
    tables = [t for name, rows in sheets if (t := _to_table(name, rows))]
    if not tables:
        raise CorruptFileError("unreadable spreadsheet: no data")
    return tables


def table_to_text(t: TableData) -> str:
    lines = [f"Sheet: {t.sheet}", " | ".join(t.header)] + [" | ".join(r) for r in t.rows]
    return "\n".join(lines)
