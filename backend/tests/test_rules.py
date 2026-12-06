from datetime import date

from app.extract.schema import InvoiceFields
from app.validate.rules import needs_review, validate_invoice
from tests.factories import INVOICE_FIELDS

TODAY = date(2026, 12, 6)


def inv(**changes) -> InvoiceFields:
    data = {**INVOICE_FIELDS, **changes}
    f = InvoiceFields.model_validate(data)
    f.field_confidence = {k: 0.95 for k in ("invoice_number", "invoice_date", "supplier_name", "customer_name",
                                             "subtotal", "tax", "total", "currency")}
    f.field_confidence.update(changes.get("field_confidence", {}))
    return f


def codes(issues):
    return sorted((i.code, i.field) for i in issues)


def test_clean_invoice_no_issues():
    f = inv()
    issues = validate_invoice(f, TODAY)
    assert issues == []
    assert needs_review(issues, f) is False


def test_missing_total_error():
    issues = validate_invoice(inv(total=None), TODAY)
    assert ("MISSING_FIELD", "total") in codes(issues)
    assert next(i for i in issues if i.field == "total").severity == "error"


def test_missing_optional_is_warning():
    f = inv(subtotal=None, tax=None)
    f.line_items = []
    issues = validate_invoice(f, TODAY)
    assert codes(issues) == [("MISSING_FIELD", "subtotal"), ("MISSING_FIELD", "tax")]
    assert all(i.severity == "warning" for i in issues)
    assert needs_review(issues, f) is False


def test_total_mismatch():
    issues = validate_invoice(inv(total="125.00"), TODAY)
    assert ("TOTAL_MISMATCH", "total") in codes(issues)


def test_tolerance():
    assert validate_invoice(inv(total="120.01"), TODAY) == []


def test_line_items_mismatch_against_subtotal():
    items = [{"description": "a", "quantity": "1", "unit_price": "10", "amount": "10"}]
    assert ("LINE_ITEMS_MISMATCH", "line_items") in codes(validate_invoice(inv(line_items=items), TODAY))


def test_line_items_gross_ok():
    # line amounts include tax: they sum to the total, not the subtotal -> fine
    items = [{"description": "a", "quantity": "1", "unit_price": "120", "amount": "120"}]
    assert validate_invoice(inv(line_items=items), TODAY) == []


def test_partial_line_amounts_not_checked():
    items = [{"description": "a", "amount": "10"}, {"description": "b", "amount": None}]
    assert "LINE_ITEMS_MISMATCH" not in [c for c, _ in codes(validate_invoice(inv(line_items=items), TODAY))]


def test_line_item_math():
    items = [{"description": "Widget", "quantity": "2", "unit_price": "30", "amount": "65"},
             {"description": "Gadget", "quantity": "1", "unit_price": "35", "amount": "35"}]
    issues = validate_invoice(inv(line_items=items), TODAY)
    assert codes(issues) == [("LINE_ITEM_MATH", "line_items[0]")]


def test_future_date():
    assert ("FUTURE_DATE", "invoice_date") in codes(validate_invoice(inv(invoice_date="2027-06-01"), TODAY))


def test_negative_and_zero():
    assert ("NEGATIVE_AMOUNT", "total") in codes(validate_invoice(
        inv(subtotal="-100", tax="-20", total="-120", line_items=[]), TODAY))
    assert ("ZERO_TOTAL", "total") in codes(validate_invoice(inv(subtotal="0", tax="0", total="0", line_items=[]), TODAY))


def test_tax_exceeds_subtotal():
    assert ("TAX_EXCEEDS_SUBTOTAL", "tax") in codes(validate_invoice(
        inv(subtotal="10", tax="20", total="30", line_items=[]), TODAY))


def test_low_confidence_flags_review():
    f = inv(field_confidence={"total": 0.3})
    issues = validate_invoice(f, TODAY)
    assert codes(issues) == [("LOW_CONFIDENCE", "total")]
    assert needs_review(issues, f) is True


def test_error_flags_review():
    f = inv(total=None)
    assert needs_review(validate_invoice(f, TODAY), f) is True


def test_messages_are_plain_language():
    msg = lambda issues, code: next(i.message for i in issues if i.code == code)  # noqa: E731
    assert msg(validate_invoice(inv(invoice_number=None), TODAY), "MISSING_FIELD") == "Invoice number is missing"
    assert msg(validate_invoice(inv(total="125.00"), TODAY), "TOTAL_MISMATCH") == \
        "Subtotal 100.00 + tax 20.00 = 120.00, but the total says 125.00"
    items = [{"description": "a", "quantity": "1", "unit_price": "10", "amount": "10"}]
    assert msg(validate_invoice(inv(line_items=items), TODAY), "LINE_ITEMS_MISMATCH") == \
        "Line items add up to 10.00, but the subtotal is 100.00"
    items = [{"description": "Widget", "quantity": "2", "unit_price": "30", "amount": "65"},
             {"description": "Gadget", "quantity": "1", "unit_price": "35", "amount": "35"}]
    assert msg(validate_invoice(inv(line_items=items), TODAY), "LINE_ITEM_MATH") == "Line 1: 2 × 30.00 should be 60.00, not 65.00"
    assert msg(validate_invoice(inv(field_confidence={"total": 0.3}), TODAY), "LOW_CONFIDENCE") == \
        "Total was hard to read (confidence 30%)"
