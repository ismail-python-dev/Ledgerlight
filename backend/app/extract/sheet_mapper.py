"""Spreadsheet tables -> invoices, deterministically, by recognising column headers.

Handles one row per invoice and one row per line item (rows grouped by invoice number).
Falls back to the LLM only when the headers are not recognised.
"""
from __future__ import annotations

import re

from ..ingest.sheet import table_to_text
from ..ingest.types import TableData
from .llm import LLMClient, extract_invoice
from .schema import FIELDS, InvoiceFields

HEADER_SYNONYMS: dict[str, list[str]] = {
    "invoice_number": ["invoice no", "invoice number", "invoice #", "invoice nr", "inv no", "inv number", "inv #",
                       "invoice id", "invoice", "document no", "document number", "doc no", "bill no",
                       "bill number", "rechnungsnummer", "facture no", "numero factura"],
    "invoice_date": ["invoice date", "date", "issue date", "date of issue", "bill date", "document date",
                     "inv date", "rechnungsdatum", "date facture"],
    "supplier_name": ["supplier", "supplier name", "vendor", "vendor name", "seller", "issuer", "from",
                      "company", "lieferant"],
    "customer_name": ["customer", "customer name", "client", "client name", "bill to", "buyer", "sold to",
                      "kunde"],
    "subtotal": ["subtotal", "sub total", "net", "net amount", "net total", "total net", "amount before tax",
                 "total excl tax", "total excl vat", "nettobetrag"],
    "tax": ["tax", "vat", "gst", "sales tax", "tax amount", "vat amount", "total tax", "mwst"],
    "total": ["total", "grand total", "amount due", "gross amount", "total amount", "gross total",
              "invoice total", "total due", "total incl tax", "total incl vat", "gross", "bruttobetrag"],
    "currency": ["currency", "curr", "ccy", "cur", "currency code"],
    "description": ["description", "item", "item description", "product", "service", "details",
                    "line description", "beschreibung"],
    "quantity": ["quantity", "qty", "units", "menge"],
    "unit_price": ["unit price", "price", "rate", "unit cost", "price per unit", "einzelpreis"],
    "amount": ["line amount", "line total", "amount", "extended amount", "line net", "item total",
               "line value"],
}
LINE_COLS = ("description", "quantity", "unit_price", "amount")
KEY_COLS = {"invoice_number", "total", "amount", "supplier_name"}
HEADER_COLS = ("invoice_date", "supplier_name", "customer_name", "total")
SUMMARY_WORDS = {"total", "totals", "sum", "grand total", "subtotal", "sub total", "summe", "gesamt", "balance"}

_LOOKUP = {syn: field for field, syns in HEADER_SYNONYMS.items() for syn in syns}


def _norm(h: str) -> str:
    return re.sub(r"[^a-z0-9#]+", " ", h.lower()).strip()


def map_columns(header: list[str]) -> dict[str, int]:
    cols: dict[str, int] = {}
    for idx, h in enumerate(header):
        field = _LOOKUP.get(_norm(h))
        if field and field not in cols:
            cols[field] = idx
    return cols


def map_table(t: TableData) -> list[InvoiceFields] | None:
    """Invoices in the table, or None when the headers are not recognised."""
    cols = map_columns(t.header)
    if len(KEY_COLS & cols.keys()) < 2:
        return None

    def get(row: list[str], field: str) -> str:
        i = cols.get(field)
        return row[i].strip() if i is not None and i < len(row) else ""

    groups: list[dict] = []
    for row in t.rows:
        number = get(row, "invoice_number")
        line = {f: get(row, f) for f in LINE_COLS if f in cols}
        has_line = any(line.get(f) for f in ("description", "amount"))
        if "invoice_number" in cols:
            is_invoice_row = number and (
                any(ch.isdigit() for ch in number)
                or (_norm(number) not in SUMMARY_WORDS and any(get(row, f) for f in HEADER_COLS)))
            if is_invoice_row:
                if not groups or groups[-1]["number"] != number:
                    groups.append({"number": number, "rows": []})
            elif not (has_line and groups):
                continue  # summary rows ("TOTAL"), notes, blank-number rows without a line item
        else:
            groups.append({"number": None, "rows": []})  # no number column: one row = one invoice
        groups[-1]["rows"].append(row)

    invoices = []
    for g in groups:
        data: dict = {}
        for f in FIELDS:
            if f in cols:
                data[f] = next((v for r in g["rows"] if (v := get(r, f))), None)
        items = []
        for r in g["rows"]:
            line = {f: get(r, f) or None for f in LINE_COLS if f in cols}
            if any(line.get(f) for f in ("description", "amount")):
                items.append(line)
        data["line_items"] = items
        inv = InvoiceFields.model_validate(data)
        inv.field_confidence = {f: (1.0 if getattr(inv, f) is not None else 0.0) for f in FIELDS}
        invoices.append(inv)
    return invoices


def extract_table(t: TableData, client: LLMClient) -> list[InvoiceFields]:
    mapped = map_table(t)
    if mapped is not None:
        return mapped
    return [extract_invoice(table_to_text(t), client)]
