"""Scoring rules of the evaluation harness."""
from evaluation.score import field_outcome, line_f1, match_invoices, score_invoice, summarize


def test_text_fields_ignore_case_spacing_and_punctuation():
    assert field_outcome("supplier_name", "ACME Ltd.", [], "acme ltd") == "correct"
    assert field_outcome("supplier_name", "ACME Ltd.", [], "ACME Corp") == "wrong"


def test_text_field_accepts_any_listed_variant():
    assert field_outcome("supplier_name", "Video Monitoring Services", ["VMS of America"], "VMS of America") == "correct"


def test_invoice_number_folds_separators():
    assert field_outcome("invoice_number", "30-220-0042344", [], "30 220 0042344") == "correct"


def test_amounts_compare_to_the_cent():
    assert field_outcome("total", "1234.50", [], "1,234.50") == "correct"
    assert field_outcome("total", "1234.50", [], "1234.49") == "wrong"
    assert field_outcome("total", "1234.50", [], 1234.5) == "correct"


def test_missing_value_is_missed():
    assert field_outcome("total", "80.30", [], None) == "missed"


def test_value_for_a_null_label_is_invented():
    assert field_outcome("tax", None, [], "12.00") == "invented"
    assert field_outcome("tax", None, [], None) == "correct_null"


def test_null_label_with_accepted_value_is_correct():
    assert field_outcome("currency", None, ["USD"], "USD") == "correct"
    assert field_outcome("currency", None, ["USD"], None) == "correct_null"
    assert field_outcome("currency", None, ["USD"], "EUR") == "invented"


def test_date_matches_iso_or_raw_accepted_text():
    assert field_outcome("invoice_date", "2000-01-20", [], "2000-01-20") == "correct"
    assert field_outcome("invoice_date", "2000-01-20", ["1/20/2000"], "2000-01-20") == "correct"
    assert field_outcome("invoice_date", "2000-01-20", [], "2000-02-20") == "wrong"


def test_line_f1_over_amounts():
    exp = [{"amount": "10.00"}, {"amount": "20.00"}]
    assert line_f1(exp, [{"amount": "10.00"}, {"amount": "25.00"}]) == 0.5
    assert line_f1(exp, [{"amount": "20.00"}, {"amount": "10.00"}]) == 1.0
    assert line_f1([], []) is None
    assert line_f1(exp, []) == 0.0
    # label holds no line amounts (e.g. only unit prices): nothing to score against
    assert line_f1([{"amount": None, "unit_price": "9.20"}], [{"amount": "9.20"}]) is None


def _label(start, end, number):
    return {"fields": {"invoice_number": number}, "accept": {}, "line_items": [],
            "page_start": start, "page_end": end, "sheet": None, "rows": None}


def test_match_by_page_range_and_count_spurious():
    labels = [_label(1, 2, "A"), _label(3, 3, "B"), _label(4, 4, "C")]
    got = [{"page_start": 3, "page_end": 3, "invoice_number": "B"},
           {"page_start": 1, "page_end": 2, "invoice_number": "A"},
           {"page_start": 9, "page_end": 9, "invoice_number": "Z"}]
    pairs, spurious = match_invoices(labels, got)
    assert [g and g["invoice_number"] for _, g in pairs] == ["A", "B", None]
    assert [s["invoice_number"] for s in spurious] == ["Z"]


def test_sheets_match_by_number_then_order():
    labels = [dict(_label(None, None, "INV-2"), sheet="S"), dict(_label(None, None, "INV-1"), sheet="S")]
    got = [{"page_start": 1, "page_end": 1, "invoice_number": "INV-1"},
           {"page_start": 1, "page_end": 1, "invoice_number": "INV-2"}]
    pairs, spurious = match_invoices(labels, got)
    assert [g["invoice_number"] for _, g in pairs] == ["INV-2", "INV-1"]
    assert spurious == []


def test_unmatched_label_scores_every_field_missed_or_null():
    lab = {"fields": {"invoice_number": "A", "invoice_date": None, "supplier_name": "S", "customer_name": None,
                      "subtotal": None, "tax": None, "total": "1.00", "currency": None},
           "accept": {}, "line_items": [{"amount": "1.00"}]}
    s = score_invoice(lab, None)
    assert s["fields"]["invoice_number"] == "missed"
    assert s["fields"]["tax"] == "correct_null"
    assert s["line_f1"] == 0.0


def test_summarize_accuracy_and_never_invents():
    rows = [{"fields": {"total": "correct", "tax": "correct_null"}},
            {"fields": {"total": "wrong", "tax": "invented"}}]
    s = summarize(rows)
    assert s["per_field"]["total"]["accuracy"] == 0.5
    assert s["overall"]["accuracy"] == 0.5
    assert s["never_invents"] == 0.5


def test_amount_variants_cover_us_eu_and_spaced_formats():
    from evaluation.components import amount_variants
    v = amount_variants("1234.50")
    assert {"123450"} <= v  # 1,234.50 / 1.234,50 / 1 234,50 all fold to the same digits
    assert "1234" in amount_variants("1234.00")


def test_findable_reports_share_of_label_values_in_text():
    from evaluation.components import findable
    inv = {"fields": {"invoice_number": "INV-7", "supplier_name": "Acme Ltd", "total": "1234.50",
                      "invoice_date": "2024-01-02", "customer_name": None, "subtotal": None, "tax": None,
                      "currency": "USD"}, "accept": {}}
    r = findable(inv, "ACME LTD\nInvoice INV 7\nTotal 1.234,50")
    assert r["fields"] == {"invoice_number": True, "supplier_name": True, "total": True}
    assert findable(inv, "ACME LTD")["share"] == round(1 / 3, 4)
