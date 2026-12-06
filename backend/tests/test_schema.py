from datetime import date
from decimal import Decimal

import pytest

from app.extract.schema import FIELDS, InvoiceFields, normalize_currency, parse_amount, parse_date


@pytest.mark.parametrize("raw,expected", [
    ("1,250.00", "1250.00"), ("1.250,00", "1250.00"), ("1 250,00", "1250.00"), ("$1,250", "1250.00"),
    ("(12.00)", "-12.00"), ("12.00-", "-12.00"), ("€ 9,99", "9.99"), ("1,234,567.891", "1234567.89"),
    (120, "120.00"), (12.5, "12.50"), ("0", "0.00"), ("1.234", "1234.00"),
    (None, None), ("abc", None), ("", None), ("N/A", None),
])
def test_parse_amount(raw, expected):
    got = parse_amount(raw)
    assert (None if got is None else str(got)) == expected


@pytest.mark.parametrize("raw,expected", [
    ("15/03/2026", date(2026, 3, 15)), ("2026-03-15", date(2026, 3, 15)), ("2026-03-05", date(2026, 3, 5)),
    ("March 15, 2026", date(2026, 3, 15)), ("15 Mar 2026", date(2026, 3, 15)), ("03/15/2026", date(2026, 3, 15)),
    ("07-APR-1999", date(1999, 4, 7)), ("15.03.2026", date(2026, 3, 15)),
    ("15 Mar", None), ("", None), (None, None), ("not a date", None),
])
def test_parse_date(raw, expected):
    assert parse_date(raw) == expected


@pytest.mark.parametrize("raw,expected", [
    ("£", "GBP"), ("usd", "USD"), ("US$", "USD"), ("€", "EUR"), ("$̃", "USD"), ("XYZ", None), (None, None),
])
def test_currency(raw, expected):
    assert normalize_currency(raw) == expected


def test_invoice_fields_coerce():
    f = InvoiceFields.model_validate({"total": "1,250.00", "currency": "€", "invoice_number": "N/A",
                                      "invoice_date": "15/03/2026",
                                      "line_items": [{"description": "x", "quantity": "2", "amount": "1.5"}]})
    assert f.total == Decimal("1250.00")
    assert f.currency == "EUR"
    assert f.invoice_number is None
    assert f.invoice_date == date(2026, 3, 15)
    assert f.line_items[0].quantity == Decimal("2")
    assert f.line_items[0].amount == Decimal("1.50")


def test_invoice_fields_strip_and_empty():
    f = InvoiceFields.model_validate({"supplier_name": "  Acme  ", "customer_name": "", "tax": "null"})
    assert f.supplier_name == "Acme" and f.customer_name is None and f.tax is None


def test_fields_order():
    assert FIELDS == ("invoice_number", "invoice_date", "supplier_name", "customer_name",
                      "subtotal", "tax", "total", "currency")
