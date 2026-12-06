"""Write gold invoices into spreadsheets of several realistic layouts.

Each writer returns (file bytes, list of GoldInvoice with sheet/rows set).
Row numbers are 1-based spreadsheet rows (the header is not counted as data).
"""
from __future__ import annotations

import copy
import csv
import io
from datetime import date

import openpyxl
import xlwt
from openpyxl.styles import Font

from .common import GoldInvoice


def _num(s: str | None) -> float | None:
    return None if s is None else float(s)


def _date(s: str | None) -> date | None:
    return None if s is None else date.fromisoformat(s)


def _with(inv: GoldInvoice, sheet: str, rows: list[int]) -> GoldInvoice:
    g = copy.deepcopy(inv)
    g.sheet, g.rows, g.page_start, g.page_end = sheet, rows, None, None
    return g


HEADER_ROW = ["Invoice No", "Invoice Date", "Supplier", "Customer", "Subtotal", "Tax", "Total", "Currency"]


def _row(inv: GoldInvoice) -> list:
    f = inv.fields
    return [f["invoice_number"], _date(f["invoice_date"]), f["supplier_name"], f["customer_name"],
            _num(f["subtotal"]), _num(f["tax"]), _num(f["total"]), f["currency"]]


def csv_one_row_per_invoice(invs: list[GoldInvoice]) -> tuple[bytes, list[GoldInvoice]]:
    """Plain CSV, comma, UTF-8, US number format."""
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(HEADER_ROW)
    gold = []
    for r, inv in enumerate(invs, start=2):
        row = _row(inv)
        row[1] = row[1].isoformat() if row[1] else ""
        w.writerow(["" if v is None else v for v in row])
        gold.append(_with(inv, "csv", [r]))
    return buf.getvalue().encode("utf-8"), gold


def csv_european(invs: list[GoldInvoice]) -> tuple[bytes, list[GoldInvoice]]:
    """Semicolon delimiter, decimal comma, dd.mm.yyyy, cp1252, different header names."""
    def eu(v):
        return "" if v is None else f"{v:,.2f}".replace(",", "_").replace(".", ",").replace("_", ".")
    buf = io.StringIO()
    w = csv.writer(buf, delimiter=";")
    w.writerow(["Invoice #", "Date", "Vendor", "Bill To", "Net Amount", "VAT", "Amount Due", "Curr."])
    gold = []
    for r, inv in enumerate(invs, start=2):
        f = inv.fields
        d = _date(f["invoice_date"])
        w.writerow([f["invoice_number"] or "", d.strftime("%d.%m.%Y") if d else "",
                    f["supplier_name"] or "", f["customer_name"] or "",
                    eu(_num(f["subtotal"])), eu(_num(f["tax"])), eu(_num(f["total"])), f["currency"] or ""])
        gold.append(_with(inv, "csv", [r]))
    return buf.getvalue().encode("cp1252", errors="replace"), gold


def xlsx_line_items(invs: list[GoldInvoice], per_sheet: int = 20) -> tuple[bytes, list[GoldInvoice]]:
    """One row per line item with invoice header columns repeated; several sheets;
    a title row and a blank row above the header (header detection must skip them)."""
    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    gold = []
    for s in range(0, len(invs), per_sheet):
        ws = wb.create_sheet(f"Batch {s // per_sheet + 1}")
        ws.append(["Accounts Payable Export"])
        ws["A1"].font = Font(bold=True, size=14)
        ws.append([])
        ws.append(HEADER_ROW + ["Description", "Quantity", "Unit Price", "Line Amount"])
        for inv in invs[s:s + per_sheet]:
            rows = []
            items = inv.line_items or [{"description": None, "quantity": None, "unit_price": None, "amount": None}]
            for li in items:
                ws.append(_row(inv) + [li["description"], _num(li["quantity"]),
                                       _num(li["unit_price"]), _num(li["amount"])])
                ws.cell(ws.max_row, 2).number_format = "yyyy-mm-dd"
                rows.append(ws.max_row)
            gold.append(_with(inv, ws.title, rows))
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue(), gold


def xlsx_messy(invs: list[GoldInvoice]) -> tuple[bytes, list[GoldInvoice]]:
    """Traps: notes above, an empty column, a TOTAL summary row and a footer note
    at the bottom. Neither the summary row nor the notes are invoices."""
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Invoices"
    ws.append(["Supplier invoices - Q3"])
    ws.append(["Prepared by finance team. Amounts in document currency."])
    ws.append([])
    ws.append(["Inv. Number", "", "Issue Date", "Seller", "Buyer", "Net", "Tax Amount", "Gross Total", "CCY"])
    gold = []
    for inv in invs:
        r = _row(inv)
        ws.append([r[0], None, r[1], r[2], r[3], r[4], r[5], r[6], r[7]])
        ws.cell(ws.max_row, 3).number_format = "dd/mm/yyyy"
        gold.append(_with(inv, ws.title, [ws.max_row]))
    ws.append([])
    ws.append(["TOTAL", None, None, None, None, None, None,
               sum(_num(i.fields["total"]) or 0 for i in invs), None])
    ws.append(["Note: figures unaudited."])
    other = wb.create_sheet("Empty")  # an empty sheet must not break parsing
    other["A1"] = None
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue(), gold


def xls_legacy(invs: list[GoldInvoice]) -> tuple[bytes, list[GoldInvoice]]:
    """Old binary Excel 97-2003 format."""
    wb = xlwt.Workbook()
    ws = wb.add_sheet("Sheet1")
    date_style = xlwt.easyxf(num_format_str="YYYY-MM-DD")
    for c, h in enumerate(HEADER_ROW):
        ws.write(0, c, h)
    gold = []
    for r, inv in enumerate(invs, start=1):
        for c, v in enumerate(_row(inv)):
            if v is None:
                continue
            ws.write(r, c, v, date_style) if isinstance(v, date) else ws.write(r, c, v)
        gold.append(_with(inv, "Sheet1", [r + 1]))
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue(), gold


def xlsx_single(inv: GoldInvoice, override: dict | None = None) -> tuple[bytes, GoldInvoice]:
    """One invoice as a small 'ERP export' workbook (used for PDF<->Excel cross checks).
    `override` changes field values in the Excel copy only."""
    g = copy.deepcopy(inv)
    if override:
        g.fields.update(override)
    data, gold = xlsx_line_items([g], per_sheet=1)
    return data, gold[0]
