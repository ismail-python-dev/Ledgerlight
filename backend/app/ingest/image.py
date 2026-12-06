"""OCR for scanned pages and image files (JPG/PNG/multi-page TIFF)."""
from __future__ import annotations

import io

import pytesseract
from PIL import Image, ImageFilter, ImageOps, ImageSequence

from .text import clean_text
from .types import CorruptFileError, PageText

MIN_WIDTH = 1600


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
    data = pytesseract.image_to_data(preprocess(img), config="--psm 6", output_type=pytesseract.Output.DICT)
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
    try:
        img = Image.open(io.BytesIO(data))
        frames = []
        for frame in ImageSequence.Iterator(img):
            frame.load()
            frames.append(frame.copy())
    except (OSError, ValueError, Image.DecompressionBombError, SyntaxError) as e:
        raise CorruptFileError("unreadable image") from e
    pages = []
    for n, frame in enumerate(frames, start=1):
        text, conf = ocr_image(frame)
        pages.append(PageText(page_no=n, text=text, method="ocr", ocr_confidence=round(conf, 3)))
    return pages
