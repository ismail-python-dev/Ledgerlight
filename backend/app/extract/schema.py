"""The structured invoice we extract, plus value normalization.

Rule: when a value is absent or unparseable it becomes None. Nothing is guessed.
"""
from __future__ import annotations

import re
from datetime import date, datetime
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

from dateutil import parser as dparser
from pydantic import BaseModel, Field, field_validator

FIELDS: tuple[str, ...] = ("invoice_number", "invoice_date", "supplier_name", "customer_name",
                           "subtotal", "tax", "total", "currency")
AMOUNT_FIELDS = ("subtotal", "tax", "total")
TEXT_FIELDS = ("invoice_number", "supplier_name", "customer_name")
NULL_TOKENS = {"", "n/a", "na", "null", "none", "-", "--", "unknown", "not available", "not found"}
CENT = Decimal("0.01")
# Column limits (models.py): Numeric(18,2) money, Numeric(18,4) qty/price, String(128)/String(512) text.
MAX_MONEY = Decimal("1e16")
MAX_QTY = Decimal("1e14")
TEXT_LIMITS = {"invoice_number": 128, "supplier_name": 512, "customer_name": 512}

CURRENCY_SYMBOLS = {"$": "USD", "US$": "USD", "USD$": "USD", "€": "EUR", "£": "GBP", "¥": "JPY", "₹": "INR",
                    "Rs": "INR", "Rs.": "INR", "A$": "AUD", "C$": "CAD", "Fr.": "CHF", "kr": "SEK", "zł": "PLN"}
ISO_CODES = {
    "USD", "EUR", "GBP", "JPY", "INR", "CHF", "AUD", "CAD", "CNY", "SEK", "NOK", "DKK", "PLN", "CZK", "HUF",
    "NZD", "SGD", "HKD", "ZAR", "MXN", "BRL", "AED", "SAR", "BDT", "PKR", "KRW", "TRY", "RUB", "ILS", "THB",
    "MYR", "IDR", "PHP", "VND", "EGP", "NGN", "KES", "QAR", "KWD", "BHD", "OMR", "RON", "BGN", "ISK", "TWD",
}


def is_null(v) -> bool:
    return v is None or (isinstance(v, str) and v.strip().lower() in NULL_TOKENS)


def _to_decimal(value) -> Decimal | None:
    if is_null(value) or isinstance(value, bool):
        return None
    if isinstance(value, (int, float, Decimal)):
        return Decimal(str(value))
    s = str(value).strip()
    if re.fullmatch(r"[+-]?\d+(\.\d+)?[eE][+-]?\d+", s):  # scientific notation, e.g. "1e20"
        try:
            return Decimal(s)
        except InvalidOperation:
            return None
    negative = (s.startswith("(") and s.endswith(")")) or s.endswith("-") or s.startswith("-")
    s = re.sub(r"[^\d.,]", "", s)
    if not re.search(r"\d", s):
        return None
    if "," in s and "." in s:
        dec = max(s.rfind(","), s.rfind("."))
        integer, frac = s[:dec], s[dec + 1:]
    elif s.count(",") + s.count(".") == 1:
        sep = "," if "," in s else "."
        integer, frac = s.split(sep)
        if len(frac) == 3 and integer and integer.strip("0"):  # "1.234" -> thousands; "0.125" stays decimal
            integer, frac = integer + frac, ""
    else:                                        # "1.234.567" or "1,234,567" or no separator
        integer, frac = s.replace(",", "").replace(".", ""), ""
    integer = re.sub(r"[.,]", "", integer) or "0"
    try:
        d = Decimal(f"{integer}.{frac or '0'}")
    except InvalidOperation:
        return None
    return -d if negative else d


def parse_amount(value) -> Decimal | None:
    """'1,250.00', '1.250,00', '1 250,00', '$1,250', '(12.00)', '12.00-' -> Decimal with 2 places."""
    d = _to_decimal(value)
    return None if d is None else d.quantize(CENT, ROUND_HALF_UP)


def parse_quantity(value) -> Decimal | None:
    d = _to_decimal(value)
    return None if d is None else d.normalize() if d == d.to_integral() else d


_HAS_YEAR = re.compile(r"\b\d{4}\b|\b\d{1,2}[/.\-]\d{1,2}[/.\-]\d{2}\b|\b\d{1,2}[ \-/.][A-Za-z]{3,9}[ \-/.]\d{2}\b")


def parse_date(value, dayfirst: bool = True) -> date | None:
    """ISO first (dateutil misreads '2026-03-05' when dayfirst=True), then day-first parsing.
    Strings without a year return None rather than inventing one."""
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if is_null(value):
        return None
    s = str(value).strip()
    try:
        return date.fromisoformat(s[:10])
    except ValueError:
        pass
    if not _HAS_YEAR.search(s):
        return None
    try:
        return dparser.parse(s, dayfirst=dayfirst, fuzzy=False).date()
    except (ValueError, OverflowError):
        try:
            return dparser.parse(s, dayfirst=dayfirst, fuzzy=True).date()
        except (ValueError, OverflowError):
            return None


def normalize_currency(value) -> str | None:
    if is_null(value):
        return None
    s = re.sub(r"[̀-ͯ]", "", str(value)).strip()  # OCR combining marks, e.g. "$̃"
    if s in CURRENCY_SYMBOLS:
        return CURRENCY_SYMBOLS[s]
    if s.upper() in ISO_CODES:
        return s.upper()
    return None


def _clean_str(v, limit: int | None = None) -> str | None:
    if is_null(v):
        return None
    s = " ".join(str(v).split())[:limit]
    return s or None


def _bounded(d: Decimal | None, limit: Decimal) -> Decimal | None:
    """Values that cannot be real (OCR-merged digits) or would overflow the column become null."""
    return None if d is None or abs(d) >= limit else d


class LineItem(BaseModel):
    description: str | None = None
    quantity: Decimal | None = None
    unit_price: Decimal | None = None
    amount: Decimal | None = None

    _desc = field_validator("description", mode="before")(lambda v: _clean_str(v, 4000))
    _qty = field_validator("quantity", mode="before")(lambda v: _bounded(parse_quantity(v), MAX_QTY))

    @field_validator("unit_price", mode="before")
    @classmethod
    def _unit(cls, v):
        d = _bounded(_to_decimal(v), MAX_QTY)
        return None if d is None else d.quantize(Decimal("0.0001"), ROUND_HALF_UP)

    @field_validator("amount", mode="before")
    @classmethod
    def _amount(cls, v):
        return _bounded(parse_amount(v), MAX_MONEY)


class InvoiceFields(BaseModel):
    invoice_number: str | None = None
    invoice_date: date | None = None
    supplier_name: str | None = None
    customer_name: str | None = None
    subtotal: Decimal | None = None
    tax: Decimal | None = None
    total: Decimal | None = None
    currency: str | None = None
    line_items: list[LineItem] = Field(default_factory=list)
    field_confidence: dict[str, float] = Field(default_factory=dict)

    @field_validator(*TEXT_FIELDS, mode="before")
    @classmethod
    def _text(cls, v, info):
        return _clean_str(v, TEXT_LIMITS[info.field_name])

    @field_validator("invoice_date", mode="before")
    @classmethod
    def _date(cls, v):
        return parse_date(v)

    @field_validator(*AMOUNT_FIELDS, mode="before")
    @classmethod
    def _money(cls, v):
        return _bounded(parse_amount(v), MAX_MONEY)

    @field_validator("currency", mode="before")
    @classmethod
    def _currency(cls, v):
        return normalize_currency(v)

    @field_validator("line_items", mode="before")
    @classmethod
    def _items(cls, v):
        return [i for i in (v or []) if isinstance(i, (dict, LineItem))]

    @field_validator("field_confidence", mode="before")
    @classmethod
    def _conf(cls, v):
        out = {}
        for k, x in (v or {}).items() if isinstance(v, dict) else []:
            try:
                out[k] = min(1.0, max(0.0, float(x)))
            except (TypeError, ValueError):
                continue
        return out
