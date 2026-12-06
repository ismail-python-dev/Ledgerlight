"""Sanity-check a generated dataset: labels agree with the files they describe.

    python -m datagen.verify data/generated
Exits non-zero if any check fails.
"""
from __future__ import annotations

import csv
import io
import json
import re
import sys
import unicodedata
import zipfile
from collections import Counter
from decimal import Decimal
from pathlib import Path

import fitz
import openpyxl
import xlrd
from PIL import Image

from .norm import parse_amount

TOL = Decimal("0.02")


def alnum(s: str) -> str:
    # NFKC folds ligatures such as "ﬀ" (ff) that PDF text extraction returns.
    return re.sub(r"[^a-z0-9]", "", unicodedata.normalize("NFKC", s).lower())


def opens(path: Path, fmt: str) -> str | None:
    """Return None if the file opens cleanly as fmt, else the reason."""
    data = path.read_bytes()
    if not data:
        return "empty"
    try:
        if fmt == "pdf":
            doc = fitz.open(stream=data, filetype="pdf")
            if doc.needs_pass:
                return "encrypted"
            if doc.page_count == 0:
                return "no pages"
            for p in doc:
                p.get_text()
        elif fmt in ("png", "jpg", "tiff"):
            im = Image.open(io.BytesIO(data))
            im.load()
        elif fmt == "xlsx":
            openpyxl.load_workbook(io.BytesIO(data), read_only=True)
        elif fmt == "xls":
            xlrd.open_workbook(file_contents=data)
        elif fmt == "csv":
            if b"\x00" in data[:4096]:
                return "binary"
            try:
                data.decode("utf-8")
            except UnicodeDecodeError:
                data.decode("cp1252")
        else:
            return "unsupported"
    except Exception as e:  # noqa: BLE001
        return f"{type(e).__name__}: {e}"[:120]
    # PyMuPDF repairs some damaged PDFs silently; report that separately.
    if fmt == "pdf" and fitz.TOOLS.mupdf_warnings():
        fitz.TOOLS.mupdf_warnings(reset=True)
        return "repaired-with-warnings"
    return None


def check_label(root: Path, lab: dict, errors: list[str], notes: Counter) -> None:
    path = root / lab["file"]
    if not path.exists():
        errors.append(f"{lab['id']}: missing file {lab['file']}")
        return
    reason = opens(path, lab["format"])
    if lab["expect_status"] == "ok":
        if reason and reason != "repaired-with-warnings":
            errors.append(f"{lab['id']}: expected readable, got {reason}")
            return
    else:
        notes[f"corrupt:{lab['category']}:{'unreadable' if reason else 'OPENS-CLEANLY'}"] += 1
        return

    invs = lab["invoices"]
    if lab["format"] == "pdf":
        doc = fitz.open(path)
        ranges = sorted((i["page_start"], i["page_end"]) for i in invs)
        if ranges and (ranges[0][0] != 1 or ranges[-1][1] != doc.page_count or
                       any(b[0] != a[1] + 1 for a, b in zip(ranges, ranges[1:]))):
            errors.append(f"{lab['id']}: page ranges {ranges[:3]}... do not tile {doc.page_count} pages")
        if lab["source"] == "synthetic":  # text layer must contain what the label says
            text = alnum("".join(p.get_text() for p in doc))
            if text:
                for inv in invs:
                    for f in ("invoice_number", "supplier_name"):
                        v = inv["fields"][f]
                        if v and alnum(v) not in text:
                            errors.append(f"{lab['id']}: {f}={v!r} not found in PDF text")
            else:
                notes["synthetic scanned pdf (no text layer)"] += 1

    if lab["format"] in ("csv", "xlsx", "xls"):
        n_rows = sum(len(i["rows"]) for i in invs)
        data_rows = count_sheet_rows(path, lab["format"])
        notes[f"sheet:{lab['category']}:{n_rows} labelled rows / {data_rows} non-empty rows"] += 1

    for inv in invs:
        check_math(lab, inv, errors)


def count_sheet_rows(path: Path, fmt: str) -> int:
    if fmt == "csv":
        raw = path.read_bytes()
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError:
            text = raw.decode("cp1252")
        delim = ";" if text.count(";") > text.count(",") else ","
        return sum(1 for r in csv.reader(io.StringIO(text), delimiter=delim) if any(r)) - 1
    if fmt == "xlsx":
        wb = openpyxl.load_workbook(path, read_only=True)
        return sum(1 for ws in wb for r in ws.iter_rows(values_only=True) if any(v is not None for v in r))
    wb = xlrd.open_workbook(str(path))
    return sum(wb.sheet_by_index(i).nrows for i in range(wb.nsheets)) - 1


def check_math(lab: dict, inv: dict, errors: list[str]) -> None:
    """For synthetic data the planted issue must really be there, and absent otherwise."""
    if lab["source"] != "synthetic" or not lab["category"].startswith("synthetic_"):
        return
    f = inv["fields"]
    sub, tax, tot = (parse_amount(f[k]) for k in ("subtotal", "tax", "total"))
    lines = inv["line_items"]
    s_lines = sum(parse_amount(li["amount"]) for li in lines)
    math_bad = any(abs(parse_amount(li["quantity"]) * parse_amount(li["unit_price"]) - parse_amount(li["amount"])) > TOL
                   for li in lines)
    total_bad = sub is not None and abs(sub + (tax or 0) - tot) > TOL
    lines_bad = abs(s_lines - (sub if sub is not None else tot)) > TOL
    exp = set(lab["expected_issues"])
    for code, actual in (("TOTAL_MISMATCH", total_bad), ("LINE_ITEMS_MISMATCH", lines_bad),
                         ("LINE_ITEM_MATH", math_bad)):
        if actual != (code in exp):
            errors.append(f"{lab['id']}: {code} expected={code in exp} actual={actual}")


def main(argv=None) -> int:
    root = Path((argv or sys.argv[1:] or ["data/generated"])[0])
    labels = [json.loads(p.read_text(encoding="utf-8")) for p in sorted((root / "labels").glob("*.json"))]
    errors: list[str] = []
    notes: Counter = Counter()
    for lab in labels:
        check_label(root, lab, errors, notes)
    by_cat = Counter(l["category"] for l in labels)
    print(f"{len(labels)} labelled files, {sum(len(l['invoices']) for l in labels)} labelled invoices")
    for k, v in sorted(by_cat.items()):
        print(f"  {k:38s} {v}")
    print("\nnotes:")
    for k, v in sorted(notes.items()):
        print(f"  {k}: {v}")
    print(f"\n{len(errors)} errors")
    for e in errors[:40]:
        print("  " + e)
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
