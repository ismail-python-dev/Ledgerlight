"""PDF pages: use the embedded text layer when it is usable, otherwise render and OCR."""
from __future__ import annotations

import io
import re

import pymupdf
from PIL import Image

from ..config import get_settings
from .image import ocr_image
from .text import clean_text
from .types import CorruptFileError, EncryptedFileError, PageText

OCR_DPI = 300
MAX_RENDER_SIDE = 6000  # px; protects against giant page sizes
_GARBAGE = re.compile(r"\(cid:\d+\)|�")

pymupdf.TOOLS.mupdf_display_errors(False)


def open_pdf(data: bytes) -> pymupdf.Document:
    try:
        doc = pymupdf.open(stream=data, filetype="pdf")
    except Exception as e:  # noqa: BLE001 - MuPDF raises several types
        raise CorruptFileError("corrupt PDF: cannot be opened") from e
    if doc.needs_pass:
        raise EncryptedFileError("encrypted PDF")
    if doc.page_count == 0:
        raise CorruptFileError("corrupt PDF: no pages")
    return doc


def page_count(data: bytes) -> int:
    return open_pdf(data).page_count


def _usable(text: str) -> bool:
    if sum(1 for c in text if not c.isspace()) < get_settings().ocr_text_min_chars:
        return False
    tokens = text.split()
    bad = sum(1 for t in tokens if _GARBAGE.search(t))
    return bad / max(1, len(tokens)) < 0.3


def extract_page(data: bytes, page_no: int) -> tuple[PageText, bytes | None]:
    """page_no is 1-based. Returns the page text and, if OCR was used, the rendered PNG."""
    doc = open_pdf(data)
    if not 1 <= page_no <= doc.page_count:
        raise CorruptFileError(f"page {page_no} out of range (1..{doc.page_count})")
    try:
        page = doc[page_no - 1]
        text = clean_text(page.get_text("text"))
        if _usable(text):
            return PageText(page_no, text, "text"), None
        longest = max(page.rect.width, page.rect.height) / 72
        dpi = min(OCR_DPI, int(MAX_RENDER_SIDE / max(longest, 1)))
        pix = page.get_pixmap(dpi=dpi, colorspace=pymupdf.csGRAY)
    except CorruptFileError:
        raise
    except Exception as e:  # noqa: BLE001
        raise CorruptFileError(f"corrupt PDF: page {page_no} cannot be read") from e
    png = pix.tobytes("png")
    ocr_text, conf = ocr_image(Image.open(io.BytesIO(png)))
    return PageText(page_no, ocr_text, "ocr", round(conf, 3)), png
