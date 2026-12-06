"""Per-invoice validation rules. Codes are stable identifiers used by the API, UI and evaluation."""
from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel

from ..config import get_settings
from ..extract.schema import FIELDS, InvoiceFields

TOL = Decimal("0.02")
LABELS = {"invoice_number": "Invoice number", "invoice_date": "Invoice date", "supplier_name": "Supplier",
          "customer_name": "Customer", "subtotal": "Subtotal", "tax": "Tax", "total": "Total", "currency": "Currency"}
REQUIRED = ("invoice_number", "invoice_date", "supplier_name", "total")
RECOMMENDED = ("customer_name", "currency", "subtotal", "tax")
# warnings that still need a human: the data may be incomplete even though nothing is provably wrong
REVIEW_WARNINGS = {"LOW_CONFIDENCE", "SEGMENT_TRUNCATED", "LONG_SEGMENT"}


class Issue(BaseModel):
    code: str
    field: str | None = None
    severity: Literal["error", "warning"]
    message: str
    related_invoice_id: int | None = None  # the other invoice of a duplicate / mismatch


def _money(d: Decimal | None) -> str:
    return "null" if d is None else f"{d:.2f}"


def validate_invoice(inv: InvoiceFields, today: date | None = None) -> list[Issue]:
    today = today or date.today()
    out: list[Issue] = []
    add = lambda code, field, sev, msg: out.append(Issue(code=code, field=field, severity=sev, message=msg))  # noqa: E731

    for f in REQUIRED:
        if getattr(inv, f) is None:
            add("MISSING_FIELD", f, "error", f"{LABELS[f]} is missing")
    for f in RECOMMENDED:
        if getattr(inv, f) is None:
            add("MISSING_FIELD", f, "warning", f"{LABELS[f]} is missing")

    for f in ("subtotal", "tax", "total"):
        v = getattr(inv, f)
        if v is not None and v < 0:
            add("NEGATIVE_AMOUNT", f, "warning", f"{LABELS[f]} is negative ({_money(v)}); is this a credit note?")
    if inv.total is not None and inv.total == 0:
        add("ZERO_TOTAL", "total", "warning", "Total is zero")

    if inv.subtotal is not None and inv.total is not None:
        expected = inv.subtotal + (inv.tax or 0)
        if abs(expected - inv.total) > TOL:
            add("TOTAL_MISMATCH", "total", "error",
                f"Subtotal {_money(inv.subtotal)} + tax {_money(inv.tax)} = {_money(expected)}, "
                f"but the total says {_money(inv.total)}")
    if inv.tax is not None and inv.subtotal is not None and inv.subtotal > 0 and inv.tax > inv.subtotal:
        add("TAX_EXCEEDS_SUBTOTAL", "tax", "warning",
            f"Tax {_money(inv.tax)} is larger than the subtotal {_money(inv.subtotal)}")

    items = inv.line_items
    if items and all(li.amount is not None for li in items):
        s = sum((li.amount for li in items), Decimal(0))
        matches_sub = inv.subtotal is not None and abs(s - inv.subtotal) <= TOL
        matches_total = inv.total is not None and abs(s - inv.total) <= TOL  # gross line items
        if (inv.subtotal is not None or inv.total is not None) and not (matches_sub or matches_total):
            target = "subtotal" if inv.subtotal is not None else "total"
            add("LINE_ITEMS_MISMATCH", "line_items", "error",
                f"Line items add up to {_money(s)}, but the {target} is {_money(getattr(inv, target))}")
    for n, li in enumerate(items):
        if li.quantity is not None and li.unit_price is not None and li.amount is not None:
            if abs(li.quantity * li.unit_price - li.amount) > TOL:
                add("LINE_ITEM_MATH", f"line_items[{n}]", "warning",
                    f"Line {n + 1}: {li.quantity.normalize():f} × {_money(li.unit_price)} should be "
                    f"{_money(li.quantity * li.unit_price)}, not {_money(li.amount)}")

    if inv.invoice_date is not None and inv.invoice_date > today + timedelta(days=1):
        add("FUTURE_DATE", "invoice_date", "warning", f"Invoice date {inv.invoice_date} is in the future")

    threshold = get_settings().review_confidence
    for f in FIELDS:
        c = inv.field_confidence.get(f)
        if getattr(inv, f) is not None and c is not None and c < threshold:
            add("LOW_CONFIDENCE", f, "warning", f"{LABELS[f]} was hard to read (confidence {round(c * 100)}%)")
    return out


def needs_review(issues: list[Issue], inv: InvoiceFields) -> bool:
    if any(i.severity == "error" or i.code in REVIEW_WARNINGS for i in issues):
        return True
    threshold = get_settings().review_confidence
    return any(getattr(inv, f) is not None and inv.field_confidence.get(f, 1.0) < threshold for f in FIELDS)
