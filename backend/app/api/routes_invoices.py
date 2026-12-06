import json

from fastapi import APIRouter, Depends, HTTPException
from pydantic import ValidationError as PydanticValidationError
from sqlalchemy.orm import Session

from .. import pipeline
from ..db import get_session
from ..extract.schema import FIELDS, InvoiceFields, is_null
from ..models import Correction, Invoice, LineItem
from ..validate.rules import LABELS
from ..search.query import index_invoice_summary
from ..validate.cross import matching_invoices
from .deps import require_api_key
from .schemas import InvoiceOut, InvoicePatch

KIND = {"invoice_date": "date", "subtotal": "amount", "tax": "amount", "total": "amount", "currency": "currency code (e.g. EUR)"}

router = APIRouter(prefix="/api/invoices", tags=["invoices"], dependencies=[Depends(require_api_key)])


def _get(session: Session, inv_id: int) -> Invoice:
    inv = session.get(Invoice, inv_id)
    if inv is None:
        raise HTTPException(404, "invoice not found")
    return inv


def _out(inv: Invoice) -> InvoiceOut:
    return InvoiceOut.model_validate({**{c: getattr(inv, c) for c in InvoiceOut.model_fields
                                         if c not in ("filename",)}, "filename": inv.document.filename})


def _s(v) -> str | None:
    """Audit-trail text of a value (Decimals keep their stored scale, dates are ISO)."""
    return None if v is None else str(v)


@router.get("/{inv_id}", response_model=InvoiceOut)
def get_invoice(inv_id: int, session: Session = Depends(get_session)):
    return _out(_get(session, inv_id))


@router.patch("/{inv_id}", response_model=InvoiceOut)
def correct_invoice(inv_id: int, patch: InvoicePatch, session: Session = Depends(get_session)):
    """Manual correction: values are coerced like extracted ones; every change is audited;
    validation (including cross-document checks) re-runs."""
    inv = _get(session, inv_id)
    unknown = set(patch.fields) - set(FIELDS)
    if unknown:
        raise HTTPException(422, f"unknown fields: {sorted(unknown)}")
    current = pipeline.to_fields(inv).model_dump()
    try:
        new = InvoiceFields.model_validate({**current, **patch.fields,
                                            **({"line_items": patch.line_items} if patch.line_items is not None else {})})
    except PydanticValidationError as e:
        raise HTTPException(422, "Some values could not be read; check the highlighted field") from e
    bad = [f for f, v in patch.fields.items() if not is_null(v) and getattr(new, f) is None]
    if bad:
        f = bad[0]
        raise HTTPException(422, f"{LABELS[f]}: “{patch.fields[f]}” is not a valid {KIND.get(f, 'value')}")
    for n, (raw, parsed) in enumerate(zip(patch.line_items or [], new.line_items if patch.line_items is not None else []), 1):
        for key, words in (("quantity", "quantity"), ("unit_price", "unit price"), ("amount", "amount")):
            if not is_null(raw.get(key)) and getattr(parsed, key) is None:
                raise HTTPException(422, f"Line {n}: {words} “{raw.get(key)}” is not a valid {'number' if key == 'quantity' else 'amount'}")

    before = matching_invoices(session, inv)
    conf = dict(inv.field_confidence or {})
    for f in patch.fields:
        old, value = getattr(inv, f), getattr(new, f)
        if old != value:
            session.add(Correction(invoice_id=inv.id, field=f, old_value=_s(old), new_value=_s(value),
                                   corrected_by=patch.corrected_by))
            setattr(inv, f, value)
        conf[f] = 1.0 if value is not None else 0.0
    if patch.line_items is not None:
        old_items = [{"description": li.description, "quantity": _s(li.quantity), "unit_price": _s(li.unit_price),
                      "amount": _s(li.amount)} for li in inv.line_items]
        inv.line_items = [LineItem(position=n, description=li.description, quantity=li.quantity,
                                   unit_price=li.unit_price, amount=li.amount) for n, li in enumerate(new.line_items)]
        session.add(Correction(invoice_id=inv.id, field="line_items", old_value=json.dumps(old_items),
                               new_value=json.dumps(new.model_dump(mode="json")["line_items"]),
                               corrected_by=patch.corrected_by))
    inv.field_confidence = conf
    session.flush()
    pipeline.validate_and_link(session, [inv] + before)
    pipeline.refresh_document_status(session, inv.document_id)
    index_invoice_summary(session, inv)
    session.commit()
    session.refresh(inv)
    return _out(inv)
