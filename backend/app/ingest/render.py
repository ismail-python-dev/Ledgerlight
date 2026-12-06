"""Render one page of a PDF or image file as a PNG of a given width (for the web app's viewer)."""
from __future__ import annotations

import io

from PIL import Image

from .pdf import open_pdf
from .types import CorruptFileError, FileType


def render_page(data: bytes, ftype: FileType, page_no: int, width: int) -> bytes:
    """page_no is 1-based. Raises IndexError when the page does not exist."""
    if ftype == FileType.PDF:
        doc = open_pdf(data)
        if not 1 <= page_no <= doc.page_count:
            raise IndexError(page_no)
        page = doc[page_no - 1]
        pix = page.get_pixmap(dpi=max(1, round(72 * width / page.rect.width)))
        img = Image.open(io.BytesIO(pix.tobytes("png")))
    elif ftype.is_image:
        try:
            img = Image.open(io.BytesIO(data))
            n_frames = getattr(img, "n_frames", 1)
        except (OSError, ValueError) as e:
            raise CorruptFileError("unreadable image") from e
        if not 1 <= page_no <= n_frames:
            raise IndexError(page_no)
        img.seek(page_no - 1)
        img = img.convert("RGB")
    else:
        raise ValueError("no page image for spreadsheets")
    if img.width != width:
        img = img.resize((width, max(1, round(img.height * width / img.width))), Image.LANCZOS)
    buf = io.BytesIO()
    img.save(buf, "PNG", optimize=True)
    return buf.getvalue()
