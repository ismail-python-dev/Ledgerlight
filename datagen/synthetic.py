"""Fully synthetic invoices (Faker) with deliberately planted problems.

Used where real data cannot help: validation-rule cases (wrong totals,
missing fields), multiple currencies/number formats, and the repo's
`samples/` folder (DocILE cannot be redistributed).
"""
from __future__ import annotations

import html
import io
import random
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP

import fitz
from faker import Faker

from .common import GoldInvoice

LOCALES = [  # locale, currency, symbol, number style, date style, tax label, tax rate
    ("en_US", "USD", "$", "us", "%m/%d/%Y", "Sales Tax", Decimal("0.08")),
    ("en_GB", "GBP", "£", "us", "%d/%m/%Y", "VAT", Decimal("0.20")),
    ("de_DE", "EUR", "€", "eu", "%d.%m.%Y", "MwSt.", Decimal("0.19")),
    ("fr_FR", "EUR", "€", "eu_space", "%d/%m/%Y", "TVA", Decimal("0.20")),
    ("en_IN", "INR", "₹", "us", "%d-%b-%Y", "GST", Decimal("0.18")),
]

CASES = {
    # case: expected validation issue codes
    "clean": [],
    "total_mismatch": ["TOTAL_MISMATCH"],
    "line_items_mismatch": ["LINE_ITEMS_MISMATCH"],
    "line_math_error": ["LINE_ITEM_MATH"],
    "no_tax_line": [],                       # subtotal/tax absent -> must be null
    "missing_invoice_number": ["MISSING_FIELD"],
    "missing_customer": ["MISSING_FIELD"],
    "future_date": ["FUTURE_DATE"],
}

PRODUCTS = ["Office chair", "Standing desk", "Laptop stand", "USB-C dock", "Printer paper A4",
            "Toner cartridge", "Monitor 27in", "Keyboard", "Consulting hours", "Software licence",
            "Cloud hosting (monthly)", "Support contract", "Shipping", "Installation service",
            "Network switch", "Ethernet cable 5m", "Whiteboard", "Desk lamp", "Webcam HD", "Headset"]

Q = Decimal("0.01")


def fmt_amount(d: Decimal, style: str) -> str:
    s = f"{d:,.2f}"
    if style == "eu":
        s = s.replace(",", "_").replace(".", ",").replace("_", ".")
    elif style == "eu_space":
        s = s.replace(",", " ").replace(".", ",")
    return s


@dataclass
class SynthInvoice:
    gold: GoldInvoice
    html: str
    case: str
    expected_issues: list[str] = field(default_factory=list)


def make_invoice(rng: random.Random, case: str, n_items: int | None = None,
                 today: date = date(2026, 12, 6)) -> SynthInvoice:
    loc, cur, sym, style, dfmt, tax_label, rate = rng.choice(LOCALES)
    fake = Faker(loc)
    fake.seed_instance(rng.randrange(2**31))
    supplier, customer = fake.company(), fake.company()
    number = f"{rng.choice(['INV', 'IN', 'RE', 'FA', 'BILL'])}-{rng.randint(2023, 2026)}-{rng.randint(1000, 99999)}"
    issued = today - timedelta(days=rng.randint(5, 900))
    if case == "future_date":
        issued = today + timedelta(days=rng.randint(40, 400))

    n = n_items or rng.randint(1, 12)
    items = []
    for _ in range(n):
        qty = Decimal(rng.choice([1, 1, 2, 3, 5, 10, 12, 25]))
        unit = Decimal(rng.randint(150, 250000)) / 100
        items.append({"description": rng.choice(PRODUCTS), "quantity": qty,
                      "unit_price": unit, "amount": (qty * unit).quantize(Q, ROUND_HALF_UP)})
    subtotal = sum((i["amount"] for i in items), Decimal(0))
    if case == "line_items_mismatch":       # one line consistent with itself, sum != subtotal
        i = items[rng.randrange(n)]
        i["unit_price"] += Decimal(rng.randint(5, 90))
        i["amount"] = (i["quantity"] * i["unit_price"]).quantize(Q, ROUND_HALF_UP)
    if case == "line_math_error":           # qty*unit != amount on one line; sums still agree
        i = items[rng.randrange(n)]
        i["amount"] += Decimal(rng.randint(3, 40))
        subtotal = sum((i["amount"] for i in items), Decimal(0))
    tax = (subtotal * rate).quantize(Q, ROUND_HALF_UP)
    total = subtotal + tax
    if case == "total_mismatch":
        total += Decimal(rng.choice([1, 5, 10, 100])) + Decimal(rng.randint(0, 99)) / 100

    show_number = case != "missing_invoice_number"
    show_customer = case != "missing_customer"
    show_tax = case != "no_tax_line"
    if not show_tax:
        total = subtotal  # printed as a single "Total" line

    A = lambda d: fmt_amount(d, style)  # noqa: E731
    rows = "".join(
        f"<tr><td>{html.escape(i['description'])}</td><td class=r>{i['quantity']}</td>"
        f"<td class=r>{A(i['unit_price'])}</td><td class=r>{A(i['amount'])}</td></tr>" for i in items)
    sums = (f"<tr><td>Subtotal</td><td class=r>{sym} {A(subtotal)}</td></tr>"
            f"<tr><td>{tax_label} {int(rate * 100)}%</td><td class=r>{sym} {A(tax)}</td></tr>"
            if show_tax else "")
    doc_html = f"""
<h1>{html.escape(supplier)}</h1>
<p>{html.escape(fake.address()).replace(chr(10), '<br>')}</p>
<h2>INVOICE</h2>
<table class=meta>
{'<tr><td>Invoice No:</td><td>' + number + '</td></tr>' if show_number else ''}
<tr><td>Invoice Date:</td><td>{issued.strftime(dfmt)}</td></tr>
<tr><td>Currency:</td><td>{cur}</td></tr>
</table>
{'<p><b>Bill To:</b><br>' + html.escape(customer) + '<br>' + html.escape(fake.address()).replace(chr(10), '<br>') + '</p>' if show_customer else ''}
<table class=items>
<tr><th>Description</th><th>Qty</th><th>Unit Price</th><th>Amount</th></tr>
{rows}
</table>
<table class=sums>
{sums}
<tr><td><b>Total</b></td><td class=r><b>{sym} {A(total)}</b></td></tr>
</table>
<p class=foot>Payment due within 30 days. Thank you for your business.</p>
"""
    s = lambda d: f"{d:.2f}"  # noqa: E731
    gold = GoldInvoice(
        fields={
            "invoice_number": number if show_number else None,
            "invoice_date": issued.isoformat(),
            "supplier_name": supplier,
            "customer_name": customer if show_customer else None,
            "subtotal": s(subtotal) if show_tax else None,
            "tax": s(tax) if show_tax else None,
            "total": s(total),
            "currency": cur,
        },
        line_items=[{"description": i["description"], "quantity": s(i["quantity"]),
                     "unit_price": s(i["unit_price"]), "amount": s(i["amount"])} for i in items],
        accept={},
    )
    issues = list(CASES[case])
    if case == "no_tax_line":
        issues = []
    return SynthInvoice(gold=gold, html=doc_html, case=case, expected_issues=issues)


CSS = """
body { font-family: sans-serif; font-size: 10pt; }
h1 { font-size: 16pt; margin-bottom: 2pt; } h2 { font-size: 14pt; }
table.items { width: 100%; border-collapse: collapse; margin-top: 10pt; }
table.items th, table.items td { border: 1px solid #888; padding: 3pt; }
table.sums { margin-top: 8pt; margin-left: 300pt; }
td.r { text-align: right; } .foot { margin-top: 20pt; color: #555; }
"""


def render_pdf(html_docs: list[str]) -> tuple[bytes, list[tuple[int, int]]]:
    """Render one or more invoices into a single PDF, each starting on a new page.

    Returns the bytes and the 1-based inclusive page range of each invoice.
    """
    buf = io.BytesIO()
    writer = fitz.DocumentWriter(buf)
    mediabox = fitz.paper_rect("a4")
    where = mediabox + (40, 40, -40, -40)
    ranges, page_no = [], 0
    for h in html_docs:
        story = fitz.Story(html=h, user_css=CSS)
        start, more = page_no + 1, 1
        while more:
            dev = writer.begin_page(mediabox)
            more, _ = story.place(where)
            story.draw(dev)
            writer.end_page()
            page_no += 1
        ranges.append((start, page_no))
    writer.close()
    return buf.getvalue(), ranges
