"""OCR for scanned pages and image files (JPG/PNG/multi-page TIFF)."""
from __future__ import annotations

import io

import pytesseract
from PIL import Image, ImageFilter, ImageOps

from ..config import get_settings

from .text import clean_text
from .types import CorruptFileError, PageText

MIN_WIDTH = 1600
OCR_TIMEOUT_S = 180


def preprocess(img: Image.Image) -> Image.Image:
    """Grayscale -> denoise at native resolution -> stretch contrast -> upscale small images.

    Contrast is stretched with cutoff=0: on sparse pages text is <1% of pixels, so a
    percentile cutoff puts the black point inside the background noise and amplifies it.
    """
    img = ImageOps.exif_transpose(img).convert("L").filter(ImageFilter.MedianFilter(3))
    img = ImageOps.autocontrast(img, cutoff=0)
    if img.width < MIN_WIDTH:
        ratio = MIN_WIDTH / img.width
        img = img.resize((MIN_WIDTH, int(img.height * ratio)), Image.LANCZOS)
    return img


def ocr_image(img: Image.Image) -> tuple[str, float]:
    """Return (text, mean word confidence 0..1)."""
    try:
        data = pytesseract.image_to_data(preprocess(img), config="--psm 6", output_type=pytesseract.Output.DICT,
                                         timeout=OCR_TIMEOUT_S)
    except RuntimeError as e:  # pytesseract raises RuntimeError on timeout
        raise CorruptFileError(f"OCR timed out after {OCR_TIMEOUT_S}s") from e
    lines: dict[tuple[int, int, int], list[str]] = {}
    confs = []
    for i, word in enumerate(data["text"]):
        conf = float(data["conf"][i])
        if conf < 0 or not word.strip():
            continue
        confs.append(conf)
        key = (data["block_num"][i], data["par_num"][i], data["line_num"][i])
        lines.setdefault(key, []).append(word)
    text = "\n".join(" ".join(words) for _, words in sorted(lines.items()))
    return clean_text(text), (sum(confs) / len(confs) / 100 if confs else 0.0)


def extract_image(data: bytes) -> list[PageText]:
    """OCR every frame (multi-page TIFF), one frame in memory at a time."""
    unreadable = (OSError, ValueError, EOFError, Image.DecompressionBombError, SyntaxError)
    try:
        img = Image.open(io.BytesIO(data))
        n_frames = getattr(img, "n_frames", 1)
    except unreadable as e:
        raise CorruptFileError("unreadable image") from e
    limit = get_settings().max_pages
    if n_frames > limit:
        raise CorruptFileError(f"too many pages ({n_frames} > {limit})")
    pages = []
    for n in range(n_frames):
        try:
            img.seek(n)
            img.load()
        except unreadable as e:
            raise CorruptFileError("unreadable image") from e
        text, conf = ocr_image(img)
        pages.append(PageText(page_no=n + 1, text=text, method="ocr", ocr_confidence=round(conf, 3)))
    return pages
