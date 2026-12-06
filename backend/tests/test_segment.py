from app.extract.segment import segment_pages
from app.ingest.types import PageText


def P(n, text):
    return PageText(n, text, "text")


def test_segment_by_invoice_number():
    pages = [P(1, "INVOICE\nInvoice No: INV-1\nitems"), P(2, "more items\ntotal 5"),
             P(3, "Invoice Number: INV-2"), P(4, "Invoice No.: INV-2 (continued)"), P(5, "Invoice # INV-3")]
    assert segment_pages(pages) == [(1, 2), (3, 4), (5, 5)]


def test_segment_page_markers():
    pages = [P(1, "Page 1 of 2\nInvoice"), P(2, "Page 2 of 2"), P(3, "Page 1 of 1")]
    assert segment_pages(pages) == [(1, 2), (3, 3)]


def test_segment_single():
    assert segment_pages([P(1, "a"), P(2, "b"), P(3, "c")]) == [(1, 3)]


def test_segment_label_value_needs_digit():
    # "Invoice No: see attached" is not an invoice number
    pages = [P(1, "Invoice No: A-100"), P(2, "Invoice No: see attached")]
    assert segment_pages(pages) == [(1, 2)]


def test_segment_value_on_next_line_and_case():
    pages = [P(1, "Invoice Number\ninv-77"), P(2, "INVOICE NUMBER: INV-77"), P(3, "Invoice number\nINV-78")]
    assert segment_pages(pages) == [(1, 2), (3, 3)]


def test_segment_unlabelled_cover_adopts_number():
    pages = [P(1, "Cover letter"), P(2, "Invoice No: X-9"), P(3, "Invoice No: X-10")]
    assert segment_pages(pages) == [(1, 2), (3, 3)]


def test_segment_empty():
    assert segment_pages([]) == []
