"""Broken and hostile files. The system must fail each one cleanly (no crash,
no retry storm) with a clear reason, or reject it at upload."""
from __future__ import annotations

import io
import random
import zipfile

import fitz


def cases(good_pdf: bytes, good_png: bytes, good_xlsx: bytes, rng: random.Random) -> list[dict]:
    """Return dicts: name, ext, data, expect_status, expect_error."""
    def encrypted() -> bytes:
        doc = fitz.open(stream=good_pdf, filetype="pdf")
        return doc.tobytes(encryption=fitz.PDF_ENCRYPT_AES_256, user_pw="secret", owner_pw="owner")

    def flipped(data: bytes, frac: float) -> bytes:
        b = bytearray(data)
        for _ in range(int(len(b) * frac)):
            b[rng.randrange(64, len(b))] = rng.randrange(256)
        return bytes(b)

    def broken_zip() -> bytes:
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr("[Content_Types].xml", "<Types")
            z.writestr("xl/workbook.xml", b"\x00garbage\xff" * 50)
        return buf.getvalue()

    return [
        dict(name="empty", ext="pdf", data=b"", expect_status="failed", expect_error="empty file"),
        dict(name="truncated", ext="pdf", data=good_pdf[: len(good_pdf) // 3],
             expect_status="failed_or_review", expect_error="corrupt"),  # MuPDF may recover pages
        dict(name="header_only", ext="pdf", data=b"%PDF-1.7\n%\xe2\xe3\xcf\xd3\n",
             expect_status="failed", expect_error="corrupt"),
        dict(name="random_bytes", ext="pdf", data=rng.randbytes(50_000),
             expect_status="failed", expect_error="content does not match extension"),
        dict(name="bitflipped", ext="pdf", data=flipped(good_pdf, 0.02),
             expect_status="failed_or_review", expect_error="corrupt"),
        dict(name="encrypted", ext="pdf", data=encrypted(),
             expect_status="failed", expect_error="encrypted PDF"),
        dict(name="exe_renamed", ext="pdf", data=b"MZ\x90\x00" + rng.randbytes(4000),
             expect_status="failed", expect_error="content does not match extension"),
        dict(name="truncated", ext="png", data=good_png[: len(good_png) // 4],
             expect_status="failed", expect_error="unreadable image"),
        dict(name="png_header_only", ext="png", data=good_png[:16] + b"\x00" * 64,
             expect_status="failed", expect_error="unreadable image"),
        dict(name="broken_zip", ext="xlsx", data=broken_zip(),
             expect_status="failed", expect_error="unreadable spreadsheet"),
        dict(name="truncated", ext="xlsx", data=good_xlsx[: len(good_xlsx) // 2],
             expect_status="failed", expect_error="unreadable spreadsheet"),
        dict(name="text_as_xlsx", ext="xlsx", data=b"this is not a spreadsheet\n" * 20,
             expect_status="failed", expect_error="content does not match extension"),
        dict(name="binary_as_csv", ext="csv", data=b"\x00\x01\x02\xff" * 2000,
             expect_status="failed", expect_error="content does not match extension"),
        dict(name="unsupported", ext="docx", data=good_xlsx,
             expect_status="rejected", expect_error="unsupported file type"),
    ]
