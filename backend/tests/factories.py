"""Build test input files in memory (every supported format, plus broken ones).

Also a CLI used by scripts/smoke.sh:  python -m tests.factories --out /tmp/smoke
"""
from __future__ import annotations

import argparse
import csv
import io
from pathlib import Path

import pymupdf as fitz
import numpy as np
import openpyxl
from PIL import Image

INVOICE_TEXT = """Acme Supplies Ltd
12 High Street, London

INVOICE
Invoice No: INV-1001
Invoice Date: 2026-03-15
Bill To: Globex Corp

Description        Qty   Unit Price   Amount
Widget               2        30.00    60.00
Gadget               1        40.00    40.00

Subtotal                              100.00
VAT 20%                                20.00
Total                         GBP     120.00
"""

INVOICE_FIELDS = {
    "invoice_number": "INV-1001", "invoice_date": "2026-03-15", "supplier_name": "Acme Supplies Ltd",
    "customer_name": "Globex Corp", "subtotal": "100.00", "tax": "20.00", "total": "120.00", "currency": "GBP",
    "line_items": [
        {"description": "Widget", "quantity": "2", "unit_price": "30.00", "amount": "60.00"},
        {"description": "Gadget", "quantity": "1", "unit_price": "40.00", "amount": "40.00"},
    ],
}


def make_text_pdf(pages: list[str]) -> bytes:
    doc = fitz.open()
    for text in pages:
        page = doc.new_page(width=595, height=842)
        page.insert_text((50, 72), text, fontsize=11, fontname="cour")
    return doc.tobytes()


def _render(text: str, dpi: int = 200) -> Image.Image:
    doc = fitz.open(stream=make_text_pdf([text]), filetype="pdf")
    pix = doc[0].get_pixmap(dpi=dpi, colorspace=fitz.csRGB)
    return Image.frombytes("RGB", (pix.width, pix.height), pix.samples)


def make_scanned_pdf(pages: list[str]) -> bytes:
    """Image-only PDF (no text layer), like a scanner produces."""
    doc = fitz.open()
    for text in pages:
        buf = io.BytesIO()
        _render(text).save(buf, "PNG")
        page = doc.new_page(width=595, height=842)
        page.insert_image(page.rect, stream=buf.getvalue())
    return doc.tobytes()


def make_image(text: str, fmt: str = "PNG", noise: bool = False) -> bytes:
    img = _render(text)
    if noise:
        arr = np.asarray(img.convert("L"), dtype=np.float32)
        arr += np.random.default_rng(0).normal(0, 18, arr.shape)
        img = Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8))
    buf = io.BytesIO()
    if fmt.upper() in ("JPG", "JPEG"):
        img.convert("RGB").save(buf, "JPEG", quality=30 if noise else 85)
    else:
        img.save(buf, fmt.upper())
    return buf.getvalue()


def make_multipage_tiff(texts: list[str]) -> bytes:
    imgs = [_render(t) for t in texts]
    buf = io.BytesIO()
    imgs[0].save(buf, "TIFF", save_all=True, append_images=imgs[1:], compression="tiff_deflate")
    return buf.getvalue()


def make_xlsx(sheets: dict[str, list[list]]) -> bytes:
    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    for name, rows in sheets.items():
        ws = wb.create_sheet(name)
        for r in rows:
            ws.append(r)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def make_xls(rows: list[list]) -> bytes:
    import xlwt
    wb = xlwt.Workbook()
    ws = wb.add_sheet("Sheet1")
    for r, row in enumerate(rows):
        for c, v in enumerate(row):
            if v is not None:
                ws.write(r, c, v)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def make_csv(rows: list[list], delimiter: str = ",", encoding: str = "utf-8") -> bytes:
    buf = io.StringIO()
    csv.writer(buf, delimiter=delimiter).writerows(rows)
    return buf.getvalue().encode(encoding)


def make_encrypted_pdf() -> bytes:
    doc = fitz.open(stream=make_text_pdf([INVOICE_TEXT]), filetype="pdf")
    return doc.tobytes(encryption=fitz.PDF_ENCRYPT_AES_256, user_pw="secret", owner_pw="owner")


SHEET_ROWS = [
    ["Invoice No", "Invoice Date", "Supplier", "Customer", "Description", "Quantity", "Unit Price",
     "Line Amount", "Subtotal", "Tax", "Total", "Currency"],
    ["INV-1001", "2026-03-15", "Acme Supplies Ltd", "Globex Corp", "Widget", 2, 30, 60, 100, 20, 120, "GBP"],
    ["INV-1001", "2026-03-15", "Acme Supplies Ltd", "Globex Corp", "Gadget", 1, 40, 40, 100, 20, 120, "GBP"],
    ["INV-1002", "2026-04-01", "Acme Supplies Ltd", "Initech", "Widget", 1, 30, 30, 30, 6, 36, "GBP"],
]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", type=Path, required=True)
    out = ap.parse_args().out
    out.mkdir(parents=True, exist_ok=True)
    (out / "invoice.pdf").write_bytes(make_text_pdf([INVOICE_TEXT]))
    (out / "invoice.png").write_bytes(make_image(INVOICE_TEXT.replace("INV-1001", "INV-2001")))
    (out / "invoices.csv").write_bytes(make_csv([[c for c in r] for r in SHEET_ROWS]).replace(b"INV-100", b"INV-300"))
    print(out)


if __name__ == "__main__":
    main()
