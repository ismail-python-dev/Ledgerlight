import json
from datetime import date
from decimal import Decimal

from app.config import get_settings
from app.extract.llm import LLMClient
from app.extract.sheet_mapper import extract_table, map_table
from app.ingest.types import TableData
from tests.factories import INVOICE_FIELDS, SHEET_ROWS


def table(rows, sheet="S"):
    return TableData(sheet, [str(c) for c in rows[0]], [[("" if c is None else str(c)) for c in r] for r in rows[1:]])


def test_one_row_per_line_item():
    invs = map_table(table(SHEET_ROWS))
    assert [i.invoice_number for i in invs] == ["INV-1001", "INV-1002"]
    a = invs[0]
    assert [li.description for li in a.line_items] == ["Widget", "Gadget"]
    assert a.total == Decimal("120.00") and a.subtotal == Decimal("100.00") and a.currency == "GBP"
    assert a.invoice_date == date(2026, 3, 15) and a.supplier_name == "Acme Supplies Ltd"
    assert a.field_confidence["total"] == 1.0


def test_one_row_per_invoice():
    rows = [["Invoice #", "Date", "Vendor", "Bill To", "Net Amount", "VAT", "Amount Due", "Curr."],
            ["A-1", "15.03.2026", "Müller GmbH", "Globex", "100,00", "19,00", "119,00", "EUR"],
            ["A-2", "16.03.2026", "Müller GmbH", "Initech", "10,00", "1,90", "11,90", "EUR"]]
    invs = map_table(table(rows))
    assert len(invs) == 2 and invs[1].total == Decimal("11.90") and invs[1].line_items == []
    assert invs[0].invoice_date == date(2026, 3, 15) and invs[0].customer_name == "Globex"


def test_summary_and_note_rows_are_not_invoices():
    rows = [["Inv. Number", "Issue Date", "Seller", "Buyer", "Net", "Tax Amount", "Gross Total", "CCY"],
            ["X-1", "2026-01-02", "Acme", "Globex", "10", "2", "12", "USD"],
            ["TOTAL", "", "", "", "", "", "12", ""],
            ["Note: figures unaudited.", "", "", "", "", "", "", ""]]
    invs = map_table(table(rows))
    assert [i.invoice_number for i in invs] == ["X-1"]


def test_missing_total_column_stays_null():
    rows = [["Invoice No", "Supplier", "Description", "Line Amount"], ["B-1", "Acme", "Thing", "5"]]
    inv = map_table(table(rows))[0]
    assert inv.total is None and inv.field_confidence["total"] == 0.0


def test_unknown_headers_falls_back_to_llm():
    calls = []

    def transport(messages):
        calls.append(messages)
        return json.dumps(INVOICE_FIELDS)
    client = LLMClient(get_settings(), transport=transport, mode="live", sleep=lambda s: None)
    t = table([["foo", "bar"], ["INV-1001 Acme Supplies Ltd Globex Corp", "120"]])
    invs = extract_table(t, client)
    assert len(calls) == 1 and len(invs) == 1


def test_mapped_table_does_not_call_llm():
    def transport(messages):
        raise AssertionError("LLM must not be called")
    client = LLMClient(get_settings(), transport=transport, mode="live")
    assert len(extract_table(table(SHEET_ROWS), client)) == 2


def test_decimal_comma_values():
    rows = [["Invoice No", "Total"], ["C-1", "1.234,50"]]
    assert map_table(table(rows))[0].total == Decimal("1234.50")


def test_number_without_digits_kept_when_row_has_invoice_data():
    # real DocILE label: invoice number "Pre-Paid"
    rows = [["Invoice No", "Supplier", "Total"], ["A-1", "Acme", "5"], ["Pre-Paid", "Globex", "7"],
            ["Grand Total", "", "12"]]
    assert [i.invoice_number for i in map_table(table(rows))] == ["A-1", "Pre-Paid"]
