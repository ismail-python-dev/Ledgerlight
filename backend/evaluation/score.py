"""Scoring rules: how an extracted invoice is compared with its label.

Independent of the extraction code on purpose (the judge must not share the defendant's parser).
Rules:
  correct       matches the canonical value or any accepted variant
  wrong         label has a value, we extracted a different one
  missed        label has a value, we returned null
  invented      label is null (nothing on the document), we returned a value not in `accept`
  correct_null  both null
"""
from __future__ import annotations

import re
import unicodedata
from collections import Counter
from decimal import Decimal, InvalidOperation

from dateutil import parser as dparser

FIELDS = ("invoice_number", "invoice_date", "supplier_name", "customer_name",
          "subtotal", "tax", "total", "currency")
AMOUNTS = ("subtotal", "tax", "total")
OUTCOMES = ("correct", "correct_null", "wrong", "missed", "invented")


def fold(s) -> str:
    return re.sub(r"[^a-z0-9]", "", unicodedata.normalize("NFKC", str(s)).lower())


def amount(v) -> Decimal | None:
    if v is None:
        return None
    if isinstance(v, (int, float, Decimal)):
        return Decimal(str(v)).quantize(Decimal("0.01"))
    s = re.sub(r"[^\d.,\-]", "", str(v))
    if not re.search(r"\d", s):
        return None
    m = re.search(r"[.,](\d{1,2})$", s)
    integer, frac = (s[:m.start()], m.group(1)) if m else (s, "0")
    try:
        return Decimal(f"{re.sub(r'[.,-]', '', integer) or '0'}.{frac}").quantize(Decimal("0.01"))
    except InvalidOperation:
        return None


def iso_date(v) -> str | None:
    if v is None:
        return None
    s = str(v).strip()
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", s):
        return s
    try:
        return dparser.parse(s, dayfirst=False, fuzzy=True).date().isoformat()
    except (ValueError, OverflowError):
        return None


def _canon(field: str, v):
    if v is None or (isinstance(v, str) and not v.strip()):
        return None
    if field in AMOUNTS:
        return amount(v)
    if field == "invoice_date":
        return iso_date(v)
    if field == "currency":
        return str(v).strip().upper()
    return fold(v) or None


def field_outcome(field: str, expected, accept: list | None, got) -> str:
    g = _canon(field, got)
    e = _canon(field, expected)
    ok = {c for c in (_canon(field, a) for a in (accept or [])) if c is not None}
    if e is not None:
        ok.add(e)
    if g is None:
        return "correct_null" if e is None else "missed"
    if g in ok:
        return "correct"
    return "invented" if e is None else "wrong"


def line_f1(expected: list[dict], got: list[dict]) -> float | None:
    """F1 over the multiset of line amounts (description wording varies too much to compare)."""
    exp = Counter(a for li in expected if (a := amount(li.get("amount"))) is not None)
    gotc = Counter(a for li in got if (a := amount(li.get("amount"))) is not None)
    if not exp:  # the label holds no line amounts: nothing to score against
        return None
    hit = sum((exp & gotc).values())
    if hit == 0:
        return 0.0
    p, r = hit / sum(gotc.values()), hit / sum(exp.values())
    return round(2 * p * r / (p + r), 4)


def _overlap(lab: dict, g: dict) -> int:
    if lab.get("page_start") is None or g.get("page_start") is None:
        return 0
    lo = max(lab["page_start"], g["page_start"])
    hi = min(lab.get("page_end") or lab["page_start"], g.get("page_end") or g["page_start"])
    return max(0, hi - lo + 1)


def match_invoices(labels: list[dict], got: list[dict]) -> tuple[list[tuple[dict, dict | None]], list[dict]]:
    """Pair each label invoice with at most one extracted invoice.
    PDFs/images: largest page overlap (ties: same invoice number). Sheets (no pages in the label):
    same invoice number, then the remaining ones in order."""
    free = list(range(len(got)))
    match: dict[int, int] = {}
    for li, lab in enumerate(labels):
        if lab.get("page_start") is None:
            continue
        num = fold(lab["fields"].get("invoice_number") or "")
        best = max(free, default=None, key=lambda gi: (_overlap(lab, got[gi]),
                                                       num != "" and fold(got[gi].get("invoice_number") or "") == num))
        if best is not None and _overlap(lab, got[best]) > 0:
            match[li] = best
            free.remove(best)
    for li, lab in enumerate(labels):  # by invoice number
        if li in match:
            continue
        num = fold(lab["fields"].get("invoice_number") or "")
        hit = next((gi for gi in free if num and fold(got[gi].get("invoice_number") or "") == num), None)
        if hit is not None:
            match[li] = hit
            free.remove(hit)
    for li, lab in enumerate(labels):  # sheets: remaining by order
        if li not in match and lab.get("page_start") is None and free:
            match[li] = free.pop(0)
    pairs = [(lab, got[match[li]] if li in match else None) for li, lab in enumerate(labels)]
    return pairs, [got[gi] for gi in free]


def score_invoice(label_inv: dict, got: dict | None) -> dict:
    g = got or {}
    fields = {f: field_outcome(f, label_inv["fields"].get(f), label_inv.get("accept", {}).get(f), g.get(f))
              for f in FIELDS}
    return {"fields": fields, "line_f1": line_f1(label_inv.get("line_items") or [], g.get("line_items") or []),
            "matched": got is not None}


def summarize(rows: list[dict]) -> dict:
    per_field = {}
    total = Counter()
    for f in FIELDS:
        c = Counter(r["fields"][f] for r in rows if f in r["fields"])
        if not c:
            continue
        n = sum(c.values())
        per_field[f] = {"n": n, "accuracy": round((c["correct"] + c["correct_null"]) / n, 4), **{o: c[o] for o in OUTCOMES}}
        total += c
    n = sum(total.values())
    nulls = total["correct_null"] + total["invented"]
    f1s = [r["line_f1"] for r in rows if r.get("line_f1") is not None]
    return {"invoices": len(rows), "per_field": per_field,
            "overall": {"n": n, "accuracy": round((total["correct"] + total["correct_null"]) / n, 4) if n else None,
                        **{o: total[o] for o in OUTCOMES}},
            "never_invents": round(total["correct_null"] / nulls, 4) if nulls else None,
            "line_f1": round(sum(f1s) / len(f1s), 4) if f1s else None}
