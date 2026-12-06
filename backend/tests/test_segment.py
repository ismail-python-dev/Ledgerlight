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


ACME = ("ACME Industrial Supplies Ltd, 14 Harbour Road, Bristol. Statement of charges for services rendered "
        "during the period. Account 88123401. Description of work, quantity, rate and extended amount follow. ")
BOLT = ("Northwind Media Group, Broadcast Sales Department, 220 Fifth Avenue, New York. Order confirmation "
        "for advertising schedule, station KXYZ, flight dates and spot counts. Contract 55120987. ")


def test_segment_unlabelled_invoices_split_when_nothing_ties_them():
    # real invoices often have no "Invoice No:" label: a page that shares nothing with the current one starts a new one
    pages = [P(1, ACME + "Total due 120.00"), P(2, BOLT + "Gross amount 300.00")]
    assert segment_pages(pages) == [(1, 1), (2, 2)]


def test_segment_shared_account_number_keeps_pages_together():
    pages = [P(1, ACME), P(2, "Further charges billed under account 88123401, listed by date with the hours "
                                  "worked, applicable discounts and the final balance which remains payable. "
                                  "Total due 120.00")]
    assert segment_pages(pages) == [(1, 2)]


def test_segment_continued_marker_keeps_pages_together():
    pages = [P(1, ACME), P(2, "Page 2 of 2. " + BOLT.replace("55120987", "x"))]
    assert segment_pages(pages) == [(1, 2)]


def test_segment_short_page_continues():
    pages = [P(1, ACME), P(2, "Thank you for your business. Total 120.00")]
    assert segment_pages(pages) == [(1, 2)]


def test_segment_line_item_page_of_open_invoice_continues():
    # page 1 has no total yet; page 2 is only more line items with new product names
    head = ("Bhardwaj Group, Swaminathan Nagar. INVOICE Invoice Date 13-Jan-2025 Bill To Dubey Marg "
            "Description Qty Unit Price Amount Whiteboard 12 953.89 Office chair 2 2499.18 Headset 3 120.00 "
            "Toner cartridge 2 1867.46 Keyboard 10 1335.17 Printer paper 1 528.35 Desk lamp 10 1226.77 ")
    more = ("Laptop stand 2 1605.68 Shipping 1 812.28 Installation service 25 1379.57 Webcam 12 2159.83 "
            "Office chair 1 330.03 Network switch 1 1181.08 Headset 10 337.92 Whiteboard 2 2014.19 Amount "
            "Standing desk 12 1319.72 Keyboard 1 838.04 Consulting hours 25 322.68 Software licence 1 134.15 ")
    assert segment_pages([P(1, head), P(2, more)]) == [(1, 2)]
