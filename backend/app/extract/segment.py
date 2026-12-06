"""Split a long PDF (e.g. 1000 pages of back-to-back invoices) into one page range per invoice.

Heuristic, no LLM call per page. A page starts a new invoice when:
  * it says "Page 1 of N" / "Page 1/N"; or
  * it has an invoice-number label whose value differs from the current invoice's; or
  * nothing ties it to the current invoice. Real invoices often carry no "Invoice No:" label, so the
    absence of a label alone is not enough to continue. A page is tied to the current invoice when it
      - is short (under ~200 characters: a totals or signature page),
      - says "page 2 of 3", "continued" or "cont'd",
      - repeats a long number (account, order or invoice number) of the invoice's first or previous page, or
      - reuses at least half of its words from those pages (30% while the previous page shows no
        total yet, e.g. a page of line items in a long invoice).
If the current invoice has no number yet (e.g. a cover page) it adopts the first number it meets.
Measured on the 500 DocILE documents chained together and on a held-out 1000-page bundle: see
reports/evaluation.md.
"""
from __future__ import annotations

import re

from ..ingest.types import PageText

_NUMBER = re.compile(r"invoice\s*(?:no\.?|number|num\.?|#)\s*[:#.]?\s*([A-Z0-9][A-Z0-9\-/.]{2,})", re.IGNORECASE)
_PAGE_ONE = re.compile(r"\bpage\s*1\s*(?:of|/)\s*\d+", re.IGNORECASE)
_CONTINUED = re.compile(r"\bpage\s*(?:[2-9]|\d{2,})\s*(?:of|/)|\bcontinued\b|\bcont'?d\b", re.IGNORECASE)
_LONG_NUMBER = re.compile(r"(?<![\w.,])[A-Z0-9][A-Z0-9\-/]{3,}(?!\w)")
_WORD = re.compile(r"[a-z]{4,}")
_CLOSES = re.compile(r"\b(?:total|amount\s+due|balance\s+due|please\s+pay)\b", re.IGNORECASE)
SHORT_PAGE = 200
WORD_SHARE = 0.5
OPEN_WORD_SHARE = 0.3  # lower bar while the previous page shows no total yet (the invoice is still open)


def _invoice_number(text: str) -> str | None:
    for m in _NUMBER.finditer(text):
        value = m.group(1).rstrip(".")
        if any(ch.isdigit() for ch in value):
            return value.upper()
    return None


def _numbers(text: str) -> set[str]:
    """Identifier-like tokens with at least 4 digits (not a bare year)."""
    return {x for x in _LONG_NUMBER.findall(text.upper())
            if sum(c.isdigit() for c in x) >= 4 and not re.fullmatch(r"(19|20)\d\d", x)}


def _words(text: str) -> set[str]:
    return set(_WORD.findall(text.lower()))


def _tied(page: str, first: str, prev: str) -> bool:
    if len(page.strip()) < SHORT_PAGE or _CONTINUED.search(page):
        return True
    if _numbers(page) & (_numbers(first) | _numbers(prev)):
        return True
    words = _words(page)
    if not words:
        return False
    share = len(words & (_words(first) | _words(prev))) / len(words)
    if share >= WORD_SHARE:
        return True
    return OPEN_WORD_SHARE is not None and share >= OPEN_WORD_SHARE and not _CLOSES.search(prev)


def segment_pages(pages: list[PageText]) -> list[tuple[int, int]]:
    pages = sorted(pages, key=lambda p: p.page_no)
    if not pages:
        return []
    ranges: list[tuple[int, int]] = []
    start, first, current = pages[0].page_no, pages[0], _invoice_number(pages[0].text)
    for prev, page in zip(pages, pages[1:]):
        number = _invoice_number(page.text)
        if _PAGE_ONE.search(page.text) or (number is not None and current is not None and number != current):
            new = True
        else:
            new = not _tied(page.text, first.text, prev.text)
        if new:
            ranges.append((start, prev.page_no))
            start, first, current = page.page_no, page, number
        elif current is None and number is not None:
            current = number
    ranges.append((start, pages[-1].page_no))
    return ranges
