"""Render PDF pages to images and degrade them to simulate poor scans/photos."""
from __future__ import annotations

import io
import random

import fitz
import numpy as np
from PIL import Image, ImageEnhance, ImageFilter

DEGRADE_LEVELS = {
    #          scale  rotate  noise  blur  jpeg  contrast
    "mild":   (0.85,  1.0,    6,     0.5,  60,   0.95),
    "medium": (0.55,  2.5,    14,    0.9,  35,   0.80),
    "severe": (0.38,  4.0,    26,    1.3,  20,   0.60),
}


def render_pages(pdf_bytes: bytes, dpi: int = 200) -> list[Image.Image]:
    doc = fitz.open(stream=pdf_bytes, filetype="pdf")
    out = []
    for page in doc:
        pix = page.get_pixmap(dpi=dpi, colorspace=fitz.csRGB)
        out.append(Image.frombytes("RGB", (pix.width, pix.height), pix.samples))
    return out


def degrade(img: Image.Image, level: str, rng: random.Random) -> Image.Image:
    scale, rot, noise, blur, _, contrast = DEGRADE_LEVELS[level]
    w, h = img.size
    img = img.convert("L").resize((max(1, int(w * scale)), max(1, int(h * scale))), Image.BILINEAR)
    img = img.rotate(rng.uniform(-rot, rot), resample=Image.BICUBIC, expand=True, fillcolor=255)
    img = ImageEnhance.Contrast(img).enhance(contrast)
    img = ImageEnhance.Brightness(img).enhance(rng.uniform(0.9, 1.1))
    arr = np.asarray(img, dtype=np.float32)
    nrng = np.random.default_rng(rng.randrange(2**32))
    arr = arr + nrng.normal(0, noise, arr.shape)
    img = Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8))
    return img.filter(ImageFilter.GaussianBlur(blur))


def augraphy_scan(img: Image.Image, seed: int) -> Image.Image:
    """Realistic print/scan artefacts (ink bleed, dirty rollers, folds) via Augraphy."""
    from augraphy import (AugraphyPipeline, BadPhotoCopy, BleedThrough, DirtyRollers,
                          Folding, InkBleed, LightingGradient, LowInkRandomLines, NoiseTexturize)
    random.seed(seed)
    np.random.seed(seed % 2**32)
    pipeline = AugraphyPipeline(
        ink_phase=[InkBleed(p=0.6), LowInkRandomLines(p=0.5)],
        paper_phase=[NoiseTexturize(p=0.7)],
        post_phase=[DirtyRollers(p=0.4), Folding(p=0.4), BadPhotoCopy(p=0.4),
                    BleedThrough(p=0.3), LightingGradient(p=0.5)],
    )
    w, h = img.size
    small = img.convert("RGB").resize((int(w * 0.7), int(h * 0.7)))
    out = pipeline(np.asarray(small))
    return Image.fromarray(out)


def encode(img: Image.Image, fmt: str, quality: int = 85) -> bytes:
    buf = io.BytesIO()
    if fmt == "JPEG":
        img.convert("RGB").save(buf, "JPEG", quality=quality)
    else:
        img.save(buf, fmt)
    return buf.getvalue()


def encode_tiff(pages: list[Image.Image]) -> bytes:
    buf = io.BytesIO()
    first, rest = pages[0], pages[1:]
    first.save(buf, "TIFF", save_all=True, append_images=rest, compression="tiff_deflate")
    return buf.getvalue()


def images_to_pdf(pages: list[Image.Image], dpi: int = 200) -> bytes:
    """Image-only PDF, i.e. what a document scanner produces (no text layer)."""
    doc = fitz.open()
    for img in pages:
        data = encode(img, "JPEG", 70)
        w, h = img.size
        page = doc.new_page(width=w * 72 / dpi, height=h * 72 / dpi)
        page.insert_image(page.rect, stream=data)
    return doc.tobytes(garbage=3, deflate=True)
