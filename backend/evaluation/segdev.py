"""Splitter development set: the 500 single DocILE PDFs chained into one virtual bundle.

    python -m evaluation.segdev            (needs evaluation.pagecache run first)
Reports exact page-range precision/recall, boundary recall, and how many multi-page invoices were cut.
The 1000-page stress PDF (DocILE train split, no overlap with these) is the held-out test: see components.
"""
from __future__ import annotations

import json
import random
from pathlib import Path

PAGES = Path("/reports/evaluation/private/pages")
LABELS = Path("/data/generated/labels")


def build(seed: int = 7):
    from app.ingest.types import PageText
    ids = sorted(p.stem for p in PAGES.glob("docile_pdf_*.json"))
    random.Random(seed).shuffle(ids)
    pages, gold, n = [], [], 0
    for i in ids:
        ps = json.loads((PAGES / f"{i}.json").read_text(encoding="utf-8"))
        gold.append((n + 1, n + len(ps)))
        for p in ps:
            n += 1
            pages.append(PageText(n, p["text"], p["method"]))
    return pages, gold


def score(pred: list[tuple[int, int]], gold: list[tuple[int, int]]) -> dict:
    pred_nonempty = set(pred)
    exact = len(pred_nonempty & set(gold))
    starts_g, starts_p = {a for a, _ in gold}, {a for a, _ in pred}
    multi = [g for g in gold if g[1] > g[0]]
    cut = sum(1 for a, b in multi if any(a < s <= b for s in starts_p))
    return {"gold": len(gold), "pred": len(pred), "exact": exact,
            "precision": round(exact / len(pred), 3), "recall": round(exact / len(gold), 3),
            "boundary_recall": round(len(starts_g & starts_p) / len(starts_g), 3),
            "false_starts": len(starts_p - starts_g), "multi_page": len(multi), "multi_page_cut": cut}


def load_file(file_id: str):
    """A cached labelled multi-invoice file (e.g. stress_0001) and its gold page ranges."""
    from app.ingest.types import PageText
    pages = [PageText(p["page_no"], p["text"], p["method"])
             for p in json.loads((PAGES / f"{file_id}.json").read_text(encoding="utf-8"))]
    lab = json.loads((LABELS / f"{file_id}.json").read_text(encoding="utf-8"))
    return pages, [(i["page_start"], i["page_end"] or i["page_start"]) for i in lab["invoices"]]


def main() -> None:
    import sys

    from app.extract.segment import segment_pages
    print("dev (500 DocILE chained):", score(segment_pages(build()[0]), build()[1]))
    for file_id in sys.argv[1:]:
        pages, gold = load_file(file_id)
        print(f"{file_id}:", score(segment_pages(pages), gold))


if __name__ == "__main__":
    main()
