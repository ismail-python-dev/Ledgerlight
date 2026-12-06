"""Tier-1 sample: which labelled files go through the real API and LLM, in priority order.

Deterministic (seed 7). Ordered so that a run cut short by the LLM budget still covers the most
informative groups first; files whose answers are already recorded cost nothing and go first.
"""
from __future__ import annotations

import hashlib
import json
import random
from collections import defaultdict
from pathlib import Path

SEED = 7
LADDER = ("docile_pdf", "image_png", "image_jpg", "image_degraded_mild", "image_degraded_medium",
          "image_degraded_severe", "image_scan_artefacts", "pdf_degraded_scan")
SHEETS = ("csv_", "xls_", "xlsx_")
SYNTH_ISSUES = ("synthetic_total_mismatch", "synthetic_line_math_error", "synthetic_missing_invoice_number",
                "synthetic_future_date", "synthetic_missing_customer", "synthetic_line_items_mismatch",
                "synthetic_no_tax_line")
CROSS = ("cross_pdf_excel_identical", "cross_pdf_excel_total", "cross_pdf_excel_date", "cross_pdf_excel_currency")
NEVER = ("pdf_large_stress", "pdf_multi_invoice_bundle")  # far too many LLM calls for the free quota


def load_labels(data: str | Path) -> dict[str, dict]:
    root = Path(data)
    return {lab["id"]: lab for lab in
            (json.loads(p.read_text(encoding="utf-8")) for p in sorted((root / "labels").glob("*.json")))}


def _sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def sample_ids(data: str | Path, samples: str | Path | None) -> list[tuple[str, str]]:
    """[(label id, group)] in upload order. group says why the file is in the sample."""
    root = Path(data)
    labels = load_labels(root)
    rng = random.Random(SEED)
    out: list[tuple[str, str]] = []
    seen: set[str] = set()

    def add(i: str, group: str) -> None:
        if i in seen or labels[i]["category"] in NEVER:
            return
        seen.add(i)
        partner = labels[i].get("pair_with")
        if partner and partner in labels and partner not in seen:
            add(partner, group)  # a cross-check needs both files: the partner goes first
        out.append((i, group))

    by_cat: dict[str, list[str]] = defaultdict(list)
    by_src: dict[str, dict[str, list[str]]] = defaultdict(lambda: defaultdict(list))
    for i, lab in labels.items():
        by_cat[lab["category"]].append(i)
        if lab["source"] in ("docile", "derived") and lab["invoices"] and lab["category"] in LADDER:
            by_src[lab["invoices"][0].get("source_id")][lab["category"]].append(i)

    # 1. the demo samples: answers already recorded (free). Matched to corpus files by content.
    if samples and Path(samples).is_dir():
        by_hash: dict[str, list[str]] = defaultdict(list)
        for i, lab in labels.items():
            by_hash[_sha(root / lab["file"])].append(i)
        for p in sorted(Path(samples).iterdir()):
            if p.is_file() and p.name != "labels.json":
                for i in by_hash.get(_sha(p), []):
                    if labels[i]["format"] == p.suffix.lower().lstrip("."):
                        add(i, "samples")

    # 2. no LLM: every corrupt file and every spreadsheet
    for cat in sorted(by_cat):
        if cat.startswith("corrupt_"):
            for i in sorted(by_cat[cat]):
                add(i, "corrupt")
    for cat in sorted(by_cat):
        if cat.startswith(SHEETS):
            for i in sorted(by_cat[cat]):
                add(i, "spreadsheet")

    # 3. quality ladder: the same DocILE invoice as PDF, clean image and degraded images
    def rungs(src: str) -> int:
        c = by_src[src]
        return sum(1 for k in LADDER if c.get(k))
    full = sorted(s for s, c in by_src.items() if c.get("docile_pdf") and rungs(s) >= 6)
    ladder = full[:5] if len(full) >= 5 else full + sorted(
        (s for s in by_src if s not in full and by_src[s].get("docile_pdf")), key=lambda s: (-rungs(s), s))[: 5 - len(full)]
    for src in ladder:
        for cat in LADDER:
            for i in sorted(by_src[src].get(cat, []))[:1]:
                add(i, "ladder")

    # 4. PDF <-> Excel cross-checks: one pair per planted difference (b = export, a = its PDF)
    for cat in CROSS:
        b = sorted(by_cat[cat])[0]
        add(labels[b]["pair_with"], "cross")
        add(b, "cross")

    # 5. synthetic invoices with planted problems (validation end to end), one per kind
    for cat in SYNTH_ISSUES:
        if by_cat[cat]:
            add(sorted(by_cat[cat])[0], "synthetic")

    # 6. more variety: TIFF, scanned PDFs, plain DocILE PDFs
    used_src = set(ladder)
    for cat, n, group in (("image_tiff_multipage", 2, "tiff"), ("pdf_degraded_scan", 3, "scanned_pdf"),
                          ("docile_pdf", 8, "docile_pdf")):
        pool = sorted(i for i in by_cat[cat]
                      if len(labels[i]["invoices"]) == 1 and labels[i]["invoices"][0].get("source_id") not in used_src)
        for i in rng.sample(pool, min(n, len(pool))):
            used_src.add(labels[i]["invoices"][0].get("source_id"))
            add(i, group)
    return out
