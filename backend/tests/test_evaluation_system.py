from evaluation.system import _as_expected, _stages, score_record

LAB = {"invoices": [{"fields": {"invoice_number": "A1", "invoice_date": None, "supplier_name": "S", "customer_name": None,
                                "subtotal": None, "tax": None, "total": "5.00", "currency": "USD"},
                     "accept": {}, "line_items": [], "page_start": 1, "page_end": 1}]}
GOT = {"invoice_number": "A1", "invoice_date": None, "supplier_name": "S", "customer_name": None, "subtotal": None,
       "tax": None, "total": "5.00", "currency": "USD", "page_start": 1, "page_end": 1, "line_items": [], "issues": []}


def test_stages_sum_per_stage_and_wall_time():
    jobs = [{"stage": "ocr", "started_at": "2026-12-06T10:00:00", "finished_at": "2026-12-06T10:00:02"},
            {"stage": "ocr", "started_at": "2026-12-06T10:00:01", "finished_at": "2026-12-06T10:00:04"},
            {"stage": "extract", "started_at": "2026-12-06T10:00:04", "finished_at": "2026-12-06T10:00:10"},
            {"stage": "index", "started_at": None, "finished_at": None}]
    assert _stages(jobs) == {"ocr": 5.0, "extract": 6.0, "_wall": 10.0}


def test_expected_status():
    assert _as_expected("ok", "needs_review")
    assert not _as_expected("ok", "failed")
    assert _as_expected("failed", "rejected")
    assert not _as_expected("rejected", "completed")
    assert _as_expected("failed_or_review", "completed")


def test_score_record_matches_and_counts_spurious():
    extra = dict(GOT, page_start=2, page_end=2, invoice_number="ZZ")
    rec = score_record({"expect_status": "ok", "status": "completed", "invoices": [GOT, extra]}, LAB)
    assert rec["as_expected"] and rec["spurious"] == 1
    assert rec["scores"][0]["fields"]["invoice_number"] == "correct"


def test_quota_hit_is_not_scored():
    rec = score_record({"expect_status": "ok", "status": "needs_review", "invoices": [GOT], "quota_hit": True}, LAB)
    assert rec["scores"] == []


def test_failed_document_counts_every_label_field_missed():
    rec = score_record({"expect_status": "ok", "status": "failed", "invoices": []}, LAB)
    assert not rec["as_expected"]
    assert rec["scores"][0]["fields"]["total"] == "missed"
