"""Duplicate detection and cross-document verification (PDF<->PDF, PDF<->Excel, ...).

Two invoices from different documents are "the same invoice" when their invoice numbers match
(ignoring case and punctuation) and their supplier names match after removing legal suffixes.
Same key values -> DUPLICATE_INVOICE (warning); different total/date/currency -> CROSS_DOC_MISMATCH (error).
"""
from __future__ import annotations

import re
import unicodedata

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..models import Document, Invoice
from .rules import Issue

COMPARED = ("total", "invoice_date", "currency")
LEGAL_SUFFIXES = {"ltd", "limited", "inc", "incorporated", "llc", "gmbh", "corp", "corporation", "co", "company",
                  "plc", "sa", "ag", "bv", "srl", "pvt", "the", "llp", "lp", "kg", "oy", "ab", "as", "nv"}


def fold_number(s: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", unicodedata.normalize("NFKC", s).upper())


def fold_supplier(s: str) -> str:
    words = re.findall(r"[a-z0-9]+", unicodedata.normalize("NFKC", s).lower())
    return "".join(w for w in words if w not in LEGAL_SUFFIXES)


def number_key_sql():
    return func.regexp_replace(func.upper(Invoice.invoice_number), "[^A-Z0-9]", "", "g")


def matching_invoices(session: Session, inv: Invoice) -> list[Invoice]:
    if not inv.invoice_number or not inv.supplier_name:
        return []
    key, supplier = fold_number(inv.invoice_number), fold_supplier(inv.supplier_name)
    if not key or not supplier:
        return []
    rows = session.scalars(
        select(Invoice).where(number_key_sql() == key, Invoice.document_id != inv.document_id,
                              Invoice.supplier_name.is_not(None)).order_by(Invoice.id))
    return [r for r in rows if fold_supplier(r.supplier_name) == supplier]


def _fmt(v) -> str:
    return "null" if v is None else str(v)


def check_cross_document(session: Session, inv: Invoice) -> list[Issue]:
    issues = []
    for other in matching_invoices(session, inv):
        filename = session.get(Document, other.document_id).filename
        diffs = [f for f in COMPARED
                 if getattr(inv, f) is not None and getattr(other, f) is not None and getattr(inv, f) != getattr(other, f)]
        if not diffs:
            issues.append(Issue(code="DUPLICATE_INVOICE", field="invoice_number", severity="warning",
                                message=f"duplicate of invoice {other.id} in {filename}",
                                related_invoice_id=other.id))
        else:
            detail = "; ".join(f"{f}: {_fmt(getattr(inv, f))} here vs {_fmt(getattr(other, f))} in {filename}"
                               for f in diffs)
            issues.append(Issue(code="CROSS_DOC_MISMATCH", field=diffs[0], severity="error",
                                message=f"same invoice as {other.id} but values differ — {detail}",
                                related_invoice_id=other.id))
    return issues
