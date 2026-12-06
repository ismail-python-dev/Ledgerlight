"""Split a long PDF (e.g. 1000 pages of back-to-back invoices) into one page range per invoice.

Heuristic, no LLM call per page:
  * "Page 1 of N" / "Page 1/N" starts a new invoice;
  * an invoice-number label whose value differs from the current invoice's starts a new one;
  * pages without a label continue the current invoice. If the current invoice has no number yet
    (e.g. a cover page) it adopts the first number it meets.
"""
from __future__ import annotations

import re

from ..ingest.types import PageText

_NUMBER = re.compile(r"invoice\s*(?:no\.?|number|num\.?|#)\s*[:#.]?\s*([A-Z0-9][A-Z0-9\-/.]{2,})", re.IGNORECASE)
_PAGE_ONE = re.compile(r"\bpage\s*1\s*(?:of|/)\s*\d+", re.IGNORECASE)


def _invoice_number(text: str) -> str | None:
    for m in _NUMBER.finditer(text):
        value = m.group(1).rstrip(".")
        if any(ch.isdigit() for ch in value):
            return value.upper()
    return None


def segment_pages(pages: list[PageText]) -> list[tuple[int, int]]:
    pages = sorted(pages, key=lambda p: p.page_no)
    if not pages:
        return []
    ranges: list[tuple[int, int]] = []
    start, current = pages[0].page_no, _invoice_number(pages[0].text)
    for prev, page in zip(pages, pages[1:]):
        number = _invoice_number(page.text)
        new = bool(_PAGE_ONE.search(page.text)) or (number is not None and current is not None and number != current)
        if new:
            ranges.append((start, prev.page_no))
            start, current = page.page_no, number
        elif current is None and number is not None:
            current = number
    ranges.append((start, pages[-1].page_no))
    return ranges
