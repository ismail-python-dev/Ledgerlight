import json
from decimal import Decimal

import pytest

from app.config import get_settings
from app.extract.llm import LLMClient, LLMError, extract_invoice, ground
from app.extract.schema import InvoiceFields
from tests.factories import INVOICE_FIELDS, INVOICE_TEXT


def fake(*responses):
    """Transport returning the given responses in order (an Exception instance is raised)."""
    calls = []

    def transport(messages):
        calls.append(messages)
        r = responses[min(len(calls) - 1, len(responses) - 1)]
        if isinstance(r, Exception):
            raise r
        return r
    transport.calls = calls
    return transport


def client(transport, tmp_path=None, mode="live"):
    return LLMClient(get_settings(), transport=transport, mode=mode,
                     replay_dir=tmp_path, sleep=lambda s: None)


def test_extracts_and_coerces():
    t = fake("```json\n" + json.dumps({**INVOICE_FIELDS, "total": "120.00"}) + "\n```")
    inv = extract_invoice(INVOICE_TEXT, client(t))
    assert inv.total == Decimal("120.00")
    assert inv.invoice_number == "INV-1001"
    assert len(inv.line_items) == 2
    assert inv.field_confidence["total"] == pytest.approx(0.9)


def test_hallucinated_number_dropped():
    t = fake(json.dumps({**INVOICE_FIELDS, "invoice_number": "INV-9999"}))
    inv = extract_invoice(INVOICE_TEXT, client(t))
    assert inv.invoice_number is None
    assert inv.field_confidence["invoice_number"] == 0.0


def test_null_field_confidence_zero():
    t = fake(json.dumps({**INVOICE_FIELDS, "tax": None}))
    inv = extract_invoice(INVOICE_TEXT, client(t))
    assert inv.tax is None and inv.field_confidence["tax"] == 0.0


def test_retry_then_success():
    t = fake("not json", json.dumps(INVOICE_FIELDS))
    extract_invoice(INVOICE_TEXT, client(t))
    assert len(t.calls) == 2


def test_retry_on_timeout():
    t = fake(TimeoutError("slow"), json.dumps(INVOICE_FIELDS))
    assert extract_invoice(INVOICE_TEXT, client(t)).total == Decimal("120.00")


def test_retry_exhausted():
    t = fake("oops")
    with pytest.raises(LLMError):
        extract_invoice(INVOICE_TEXT, client(t))
    assert len(t.calls) == 3


def test_non_object_json_rejected():
    with pytest.raises(LLMError):
        extract_invoice(INVOICE_TEXT, client(fake("[1, 2]")))


def test_replay_hit_and_miss(tmp_path):
    rec = client(fake(json.dumps(INVOICE_FIELDS)), tmp_path, mode="record")
    rec.complete_json("sys", "user-1")
    replay = client(fake(RuntimeError("network must not be used")), tmp_path, mode="replay")
    assert replay.complete_json("sys", "user-1")["invoice_number"] == "INV-1001"
    with pytest.raises(LLMError, match="no recording"):
        replay.complete_json("sys", "user-2")


def test_truncation_keeps_tail():
    t = fake(json.dumps(INVOICE_FIELDS))
    text = "x" * 100_000 + "\nTOTAL 999"
    extract_invoice(text, client(t))
    sent = t.calls[0][-1]["content"]
    assert "TOTAL 999" in sent and len(sent) < 70_000


def test_ground_accepts_spacing_and_case():
    f = InvoiceFields(invoice_number="inv 1001", supplier_name="ACME SUPPLIES LTD")
    g = ground(f, INVOICE_TEXT)
    assert g.invoice_number == "inv 1001" and g.supplier_name == "ACME SUPPLIES LTD"


def test_recorded_live_response_replays():
    """A real model answer (recorded once with LLM_MODE=record) still parses and grounds.
    If the prompt changes, re-record: python -m app.extract.llm < text (LLM_MODE=record)."""
    inv = extract_invoice(INVOICE_TEXT, LLMClient(get_settings(), mode="replay"))
    assert inv.invoice_number == "INV-1001" and inv.total == Decimal("120.00") and inv.currency == "GBP"


def test_record_mode_reuses_existing_recordings(tmp_path):
    """record = replay when an answer is already recorded, else call the model and save it (saves free quota)."""
    first = client(fake(json.dumps(INVOICE_FIELDS)), tmp_path, mode="record")
    first.complete_json("sys", "user-1")
    t = fake(RuntimeError("must not be called"))
    again = client(t, tmp_path, mode="record")
    assert again.complete_json("sys", "user-1")["invoice_number"] == "INV-1001"
    assert t.calls == []
