"""Shared helpers: gold-label structure and the manifest writer."""
from __future__ import annotations

import csv
import hashlib
import json
from dataclasses import dataclass, field, asdict
from pathlib import Path

SCALAR_FIELDS = (
    "invoice_number", "invoice_date", "supplier_name", "customer_name",
    "subtotal", "tax", "total", "currency",
)


@dataclass
class GoldInvoice:
    """Ground truth for one invoice inside a file.

    fields:  canonical expected values (None = must be null).
    accept:  extra acceptable answers per field (raw text, alternates).
    page_start/page_end are 1-based inclusive (PDF/image); sheet/rows for spreadsheets.
    """
    fields: dict
    line_items: list[dict] = field(default_factory=list)
    accept: dict = field(default_factory=dict)
    page_start: int | None = None
    page_end: int | None = None
    sheet: str | None = None
    rows: list[int] | None = None
    source_id: str | None = None


@dataclass
class Label:
    id: str
    file: str                      # path relative to the dataset root
    format: str                    # pdf|jpg|png|tiff|xlsx|xls|csv|docx
    category: str                  # e.g. docile_pdf, image_degraded_medium, corrupt_truncated
    source: str                    # docile | synthetic | derived
    split: str                     # eval | stress | samples
    expect_status: str = "ok"      # ok | failed | failed_or_review (partly recoverable) | rejected (HTTP 415)
    expect_error: str | None = None
    invoices: list[GoldInvoice] = field(default_factory=list)
    expected_issues: list[str] = field(default_factory=list)
    pair_with: str | None = None   # cross-verification partner label id
    notes: str = ""


class Dataset:
    def __init__(self, root: Path):
        self.root = root
        self.labels: list[Label] = []
        (root / "labels").mkdir(parents=True, exist_ok=True)

    def write_file(self, rel: str, data: bytes) -> Path:
        p = self.root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
        return p

    def add(self, label: Label, data: bytes | None = None) -> Label:
        if data is not None:
            self.write_file(label.file, data)
        self.labels.append(label)
        return label

    def save(self) -> None:
        for lab in self.labels:
            p = self.root / "labels" / f"{lab.id}.json"
            p.write_text(json.dumps(asdict(lab), indent=2, ensure_ascii=False), encoding="utf-8")
        with open(self.root / "manifest.csv", "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(["id", "file", "format", "category", "source", "split",
                        "expect_status", "expect_error", "n_invoices", "expected_issues",
                        "pair_with", "sha256", "size_bytes"])
            for lab in self.labels:
                fp = self.root / lab.file
                data = fp.read_bytes()
                w.writerow([lab.id, lab.file, lab.format, lab.category, lab.source, lab.split,
                            lab.expect_status, lab.expect_error or "", len(lab.invoices),
                            "|".join(lab.expected_issues), lab.pair_with or "",
                            hashlib.sha256(data).hexdigest(), len(data)])
