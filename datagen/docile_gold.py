"""Convert DocILE annotations into our gold-label format.

Mapping (DocILE fieldtype -> our field):
  document_id -> invoice_number          date_issue -> invoice_date
  vendor_name -> supplier_name           customer_billing_name -> customer_name
  amount_total_net -> subtotal           amount_total_tax -> tax
  amount_total_gross (else amount_due) -> total
  currency_code_amount_due -> currency
A field with no annotation is expected to be null: DocILE annotators label
every occurrence of these field types, so "not labelled" means "not on the page".
"""
from __future__ import annotations

import json
from collections import OrderedDict
from pathlib import Path

from .common import GoldInvoice
from .norm import amount_str, date_str, normalize_currency

FIELD_MAP = {
    "invoice_number": ["document_id"],
    "invoice_date": ["date_issue"],
    "supplier_name": ["vendor_name"],
    "customer_name": ["customer_billing_name"],
    "subtotal": ["amount_total_net"],
    "tax": ["amount_total_tax"],
    "total": ["amount_total_gross", "amount_due"],
    "currency": ["currency_code_amount_due"],
}
# Alternates the evaluator may also accept (labelled, but a different role).
ALT_MAP = {"customer_name": ["customer_delivery_name"]}
AMOUNTS = {"subtotal", "tax", "total"}


class Docile:
    def __init__(self, root: Path):
        self.root = root

    def ids(self, split: str) -> list[str]:
        return json.loads((self.root / f"{split}.json").read_text())

    def pdf_path(self, doc_id: str) -> Path:
        return self.root / "pdfs" / f"{doc_id}.pdf"

    def annotation(self, doc_id: str) -> dict:
        return json.loads((self.root / "annotations" / f"{doc_id}.json").read_text(encoding="utf-8"))

    def gold(self, doc_id: str) -> GoldInvoice:
        ann = self.annotation(doc_id)
        by_type: dict[str, list[str]] = {}
        for f in sorted(ann["field_extractions"], key=lambda f: f["page"]):
            text = (f.get("text") or "").strip()
            if text:
                by_type.setdefault(f["fieldtype"], []).append(text)

        fields, accept = {}, {}
        for ours, theirs in FIELD_MAP.items():
            raw = [t for ft in theirs for t in by_type.get(ft, [])]
            raw += [t for ft in ALT_MAP.get(ours, []) for t in by_type.get(ft, [])]
            primary = next((t for ft in theirs for t in by_type.get(ft, [])), None)
            if ours in AMOUNTS:
                fields[ours] = amount_str(primary)
            elif ours == "invoice_date":
                fields[ours] = date_str(primary, dayfirst=False)
            elif ours == "currency":
                fields[ours] = normalize_currency(primary)
            else:
                fields[ours] = primary
            alts = list(OrderedDict.fromkeys(raw))
            if alts:
                accept[ours] = alts
        meta = ann["metadata"]
        if fields["currency"] is None and meta.get("currency") not in (None, "other"):
            # Currency only implied by the document (e.g. no symbol labelled) — accept
            # both null and the document-level currency.
            accept.setdefault("currency", []).append(meta["currency"].upper())

        return GoldInvoice(
            fields=fields,
            line_items=self._line_items(ann),
            accept=accept,
            page_start=1,
            page_end=meta["page_count"],
            source_id=doc_id,
        )

    @staticmethod
    def _line_items(ann: dict) -> list[dict]:
        rows: dict[int, dict[str, str]] = {}
        for f in ann["line_item_extractions"]:
            text = (f.get("text") or "").strip()
            if not text:
                continue
            row = rows.setdefault(f["line_item_id"], {})
            ft = f["fieldtype"]
            if ft == "line_item_description":
                row[ft] = (row.get(ft, "") + " " + text).strip()
            else:
                row.setdefault(ft, text)
        items = []
        for _, r in sorted(rows.items()):
            desc = r.get("line_item_description")
            qty = r.get("line_item_quantity")
            unit = r.get("line_item_unit_price_gross") or r.get("line_item_unit_price_net")
            amount = r.get("line_item_amount_gross") or r.get("line_item_amount_net")
            if not any([desc, qty, unit, amount]):
                continue
            items.append({
                "description": " ".join(desc.split()) if desc else None,
                "quantity": amount_str(qty) if qty else None,
                "unit_price": amount_str(unit),
                "amount": amount_str(amount),
            })
        return items
