"""Value normalization shared by the gold-label builders.

Gold labels store amounts as strings "1234.50", dates as ISO "YYYY-MM-DD",
currencies as ISO-4217 codes. The raw text is kept separately so the
evaluator can also accept it.
"""
from __future__ import annotations

import re
from datetime import date
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

from dateutil import parser as dparser

CURRENCY_SYMBOLS = {
    "$": "USD", "US$": "USD", "€": "EUR", "£": "GBP", "¥": "JPY",
    "₹": "INR", "Rs": "INR", "Rs.": "INR", "CHF": "CHF", "A$": "AUD", "C$": "CAD",
}
ISO_CODES = {
    "USD", "EUR", "GBP", "JPY", "INR", "CHF", "AUD", "CAD", "CNY", "SEK", "NOK",
    "DKK", "PLN", "CZK", "HUF", "NZD", "SGD", "HKD", "ZAR", "MXN", "BRL", "AED",
    "SAR", "BDT", "PKR", "KRW", "TRY", "RUB",
}

_AMOUNT_CLEAN = re.compile(r"[^\d.,\-()]")


def parse_amount(value) -> Decimal | None:
    """Parse '1,250.00', '1.250,00', '1 250,00', '$1,250', '(12.00)', '12.00-'."""
    if value is None:
        return None
    if isinstance(value, (int, float, Decimal)):
        return Decimal(str(value)).quantize(Decimal("0.01"), ROUND_HALF_UP)
    s = str(value).strip()
    if not s:
        return None
    negative = (s.startswith("(") and s.endswith(")")) or s.endswith("-") or s.startswith("-")
    s = _AMOUNT_CLEAN.sub("", s).strip("()-")
    if not s or not re.search(r"\d", s):
        return None
    m = re.search(r"[.,](\d{1,2})$", s)
    if m:
        integer, frac = s[: m.start()], m.group(1)
    else:
        integer, frac = s, "0"
    integer = re.sub(r"[.,]", "", integer)
    if not integer:
        integer = "0"
    try:
        d = Decimal(f"{integer}.{frac}")
    except InvalidOperation:
        return None
    if negative:
        d = -d
    return d.quantize(Decimal("0.01"), ROUND_HALF_UP)


def amount_str(value) -> str | None:
    d = parse_amount(value)
    return None if d is None else f"{d:.2f}"


def parse_date(value, dayfirst: bool = False) -> date | None:
    if value is None:
        return None
    s = str(value).strip()
    if not s or not re.search(r"\d", s):
        return None
    if not re.search(r"\b\d{4}\b|\b\d{1,2}[/.\-]\d{1,2}[/.\-]\d{2}\b|'\d{2}\b|\b[A-Za-z]{3,9}[ .\-]?\d{2}\b", s):
        return None  # no year present -> don't invent one
    try:
        return dparser.parse(s, dayfirst=dayfirst, fuzzy=True).date()
    except (ValueError, OverflowError):
        return None


def date_str(value, dayfirst: bool = False) -> str | None:
    d = parse_date(value, dayfirst)
    return None if d is None else d.isoformat()


def normalize_currency(value) -> str | None:
    if value is None:
        return None
    s = re.sub(r"[̀-ͯ]", "", str(value)).strip()  # drop OCR combining marks
    if not s:
        return None
    if s in CURRENCY_SYMBOLS:
        return CURRENCY_SYMBOLS[s]
    up = s.upper()
    if up in ISO_CODES:
        return up
    for sym, code in CURRENCY_SYMBOLS.items():
        if s.startswith(sym):
            return code
    return None
