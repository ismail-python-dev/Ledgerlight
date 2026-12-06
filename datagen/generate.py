"""Build the evaluation/test dataset.

    python -m datagen.generate --docile data/docile --out data/generated --samples-out samples

Output: <out>/manifest.csv, <out>/labels/<id>.json and the files themselves.
Everything derived from DocILE stays under <out> (git-ignored, research licence).
<samples-out> receives a small, fully synthetic set that is safe to commit.
"""
from __future__ import annotations

import argparse
import copy
import json
import random
import shutil
import sys
import time
from dataclasses import asdict
from datetime import date, timedelta
from pathlib import Path

import fitz

from . import corrupt, images, sheets, synthetic
from .common import Dataset, GoldInvoice, Label
from .docile_gold import Docile

COUNTS = {
    "full": dict(img=60, tiff=30, degrade=40, augraphy=40, degraded_pdf=20, bundle=50,
                 stress_pages=1000, sheet_docs=100, cross=30, synth_per_case=6, synth_clean=32),
    "quick": dict(img=4, tiff=2, degrade=3, augraphy=2, degraded_pdf=2, bundle=5,
                  stress_pages=40, sheet_docs=12, cross=6, synth_per_case=1, synth_clean=3),
}


def log(msg: str) -> None:
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


class Builder:
    def __init__(self, docile: Docile, ds: Dataset, counts: dict, seed: int):
        self.d, self.ds, self.c = docile, ds, counts
        self.rng = random.Random(seed)
        self.seq: dict[str, int] = {}

    def nid(self, cat: str) -> str:
        self.seq[cat] = self.seq.get(cat, 0) + 1
        return f"{cat}_{self.seq[cat]:04d}"

    # ---------------- DocILE-derived (real content, human labels) -----------------
    def docile_pdfs(self, val: list[str]) -> None:
        for doc_id in val:
            lid = self.nid("docile_pdf")
            g = self.d.gold(doc_id)
            self.ds.add(Label(lid, f"docile/pdf/{doc_id}.pdf", "pdf", "docile_pdf", "docile", "eval",
                              invoices=[g]), self.d.pdf_path(doc_id).read_bytes())
        log(f"docile_pdf: {len(val)}")

    def docile_images(self, val: list[str]) -> None:
        single = [i for i in val if self.d.gold(i).page_end == 1]
        multi = [i for i in val if self.d.gold(i).page_end > 1]
        pick = self.rng.sample(single, self.c["img"] * 2)
        for doc_id, fmt, ext in ([(i, "PNG", "png") for i in pick[: self.c["img"]]] +
                                 [(i, "JPEG", "jpg") for i in pick[self.c["img"]:]]):
            img = images.render_pages(self.d.pdf_path(doc_id).read_bytes(), dpi=200)[0]
            lid = self.nid(f"image_{ext}")
            self.ds.add(Label(lid, f"images/{ext}/{doc_id}.{ext}", ext, f"image_{ext}", "derived", "eval",
                              invoices=[self.d.gold(doc_id)]), images.encode(img, fmt))
        for doc_id in self.rng.sample(multi, min(self.c["tiff"], len(multi))):
            pages = images.render_pages(self.d.pdf_path(doc_id).read_bytes(), dpi=200)
            self.ds.add(Label(self.nid("image_tiff"), f"images/tiff/{doc_id}.tiff", "tiff", "image_tiff_multipage",
                              "derived", "eval", invoices=[self.d.gold(doc_id)]), images.encode_tiff(pages))
        log(f"images: png/jpg {len(pick)}, tiff {self.c['tiff']}")

    def docile_degraded(self, val: list[str]) -> None:
        single = [i for i in val if self.d.gold(i).page_end == 1]
        pick = self.rng.sample(single, self.c["degrade"])
        for doc_id in pick:  # same documents at three quality levels -> accuracy vs quality curve
            img = images.render_pages(self.d.pdf_path(doc_id).read_bytes(), dpi=200)[0]
            for level, (*_, q, _c) in images.DEGRADE_LEVELS.items():
                out = images.degrade(img, level, self.rng)
                self.ds.add(Label(self.nid(f"degraded_{level}"), f"images/degraded/{level}/{doc_id}.jpg", "jpg",
                                  f"image_degraded_{level}", "derived", "eval", invoices=[self.d.gold(doc_id)]),
                            images.encode(out, "JPEG", q))
        for doc_id in self.rng.sample(single, self.c["augraphy"]):
            img = images.render_pages(self.d.pdf_path(doc_id).read_bytes(), dpi=200)[0]
            out = images.augraphy_scan(img, self.rng.randrange(2**31))
            self.ds.add(Label(self.nid("augraphy"), f"images/augraphy/{doc_id}.png", "png", "image_scan_artefacts",
                              "derived", "eval", invoices=[self.d.gold(doc_id)]), images.encode(out, "PNG"))
        for doc_id in self.rng.sample(val, self.c["degraded_pdf"]):  # scanner-style image-only PDF
            pages = images.render_pages(self.d.pdf_path(doc_id).read_bytes(), dpi=200)
            scale = images.DEGRADE_LEVELS["medium"][0]
            pages = [images.degrade(p, "medium", self.rng) for p in pages]
            self.ds.add(Label(self.nid("degraded_pdf"), f"pdf/degraded/{doc_id}.pdf", "pdf", "pdf_degraded_scan",
                              "derived", "eval", invoices=[self.d.gold(doc_id)]),
                        images.images_to_pdf(pages, dpi=int(200 * scale)))
        log("degraded images and scans done")

    def _merge(self, doc_ids: list[str]) -> tuple[bytes, list[GoldInvoice]]:
        out, gold, page = fitz.open(), [], 0
        for doc_id in doc_ids:
            src = fitz.open(self.d.pdf_path(doc_id))
            out.insert_pdf(src)
            g = self.d.gold(doc_id)
            g.page_start, g.page_end = page + 1, page + src.page_count
            page += src.page_count
            gold.append(g)
        return out.tobytes(garbage=3, deflate=True), gold

    def bundles(self, val: list[str], train: list[str]) -> None:
        data, gold = self._merge(self.rng.sample(val, self.c["bundle"]))
        self.ds.add(Label(self.nid("bundle"), "pdf/bundle/val_bundle.pdf", "pdf", "pdf_multi_invoice_bundle",
                          "derived", "eval", invoices=gold,
                          notes="many invoices concatenated; tests invoice segmentation"), data)
        ids, pages = [], 0
        pool = train[:]
        self.rng.shuffle(pool)
        for doc_id in pool:
            if pages >= self.c["stress_pages"]:
                break
            ids.append(doc_id)
            pages += self.d.gold(doc_id).page_end
        data, gold = self._merge(ids)
        self.ds.add(Label(self.nid("stress"), f"pdf/stress/bundle_{pages}p.pdf", "pdf", "pdf_large_stress",
                          "docile", "stress", invoices=gold,
                          notes=f"{pages} pages, {len(ids)} invoices (DocILE train). Throughput + segmentation."), data)
        log(f"bundles: val {self.c['bundle']} docs; stress {pages} pages / {len(ids)} invoices "
            f"({len(data) / 1e6:.0f} MB)")

    def docile_sheets(self, val: list[str]) -> None:
        ok = [i for i in val if self.d.gold(i).fields["invoice_number"] and self.d.gold(i).fields["total"]]
        pick = [self.d.gold(i) for i in self.rng.sample(ok, min(self.c["sheet_docs"], len(ok)))]
        with_items = [g for g in pick if g.line_items]
        n = len(pick)
        for name, fmt, cat, fn, invs in [
            ("invoices", "csv", "csv_row_per_invoice", sheets.csv_one_row_per_invoice, pick),
            ("invoices_eu", "csv", "csv_european", sheets.csv_european, pick[: n // 2]),
            ("line_items", "xlsx", "xlsx_row_per_line_item", sheets.xlsx_line_items, with_items),
            ("messy", "xlsx", "xlsx_messy_layout", sheets.xlsx_messy, pick[: max(3, n // 3)]),
            ("legacy", "xls", "xls_legacy", sheets.xls_legacy, pick[n // 2:]),
        ]:
            data, gold = fn(invs)
            self.ds.add(Label(self.nid(cat), f"sheets/{name}.{fmt}", fmt, cat, "derived", "eval", invoices=gold),
                        data)
        log(f"spreadsheets from {n} DocILE invoices ({len(with_items)} with line items)")

    def docile_cross(self, val: list[str]) -> None:
        """PDF <-> Excel: the same invoice in an 'ERP export'; sometimes a value differs."""
        ok = [i for i in val if all(self.d.gold(i).fields[k] for k in ("invoice_number", "supplier_name", "total"))]
        pick = self.rng.sample(ok, min(self.c["cross"], len(ok)))
        k = len(pick)
        plans = (["identical"] * (k // 3) + ["total"] * (k // 3) + ["date"] * (k // 6))
        plans += ["currency"] * (k - len(plans))
        for doc_id, plan in zip(pick, plans):
            g = self.d.gold(doc_id)
            override, issue = {}, "DUPLICATE_INVOICE"
            if plan == "total":
                t = float(g.fields["total"])
                override["total"] = f"{t * self.rng.choice([1.05, 1.1, 0.9]) + 1:.2f}"
                issue = "CROSS_DOC_MISMATCH"
            elif plan == "date":
                base = date.fromisoformat(g.fields["invoice_date"]) if g.fields["invoice_date"] else date(2000, 1, 1)
                override["invoice_date"] = (base + timedelta(days=self.rng.randint(3, 40))).isoformat()
                issue = "CROSS_DOC_MISMATCH"
            elif plan == "currency":
                override["currency"] = "EUR" if g.fields["currency"] != "EUR" else "USD"
                issue = "CROSS_DOC_MISMATCH"
            pid = self.nid("cross_pdf_excel")
            a, b = f"{pid}_a", f"{pid}_b"
            self.ds.add(Label(a, f"cross/pdf_excel/{pid}/{doc_id}.pdf", "pdf", "cross_pdf_excel_source", "docile",
                              "eval", invoices=[g], pair_with=b), self.d.pdf_path(doc_id).read_bytes())
            data, gx = sheets.xlsx_single(g, override)
            self.ds.add(Label(b, f"cross/pdf_excel/{pid}/{doc_id}_export.xlsx", "xlsx", f"cross_pdf_excel_{plan}",
                              "derived", "eval", invoices=[gx], expected_issues=[issue], pair_with=a,
                              notes=f"changed: {sorted(override) or 'nothing'}"), data)
        log(f"PDF<->Excel pairs: {k}")

    # ---------------- Synthetic (planted problems) -----------------
    def synthetic(self) -> list[tuple[Label, synthetic.SynthInvoice]]:
        made = []
        cases = ["clean"] * self.c["synth_clean"]
        for case in synthetic.CASES:
            if case != "clean":
                cases += [case] * self.c["synth_per_case"]
        for case in cases:
            inv = synthetic.make_invoice(self.rng, case)
            data, ranges = synthetic.render_pdf([inv.html])
            inv.gold.page_start, inv.gold.page_end = ranges[0]
            lab = self.ds.add(Label(self.nid("synth_pdf"), f"synthetic/pdf/{case}/{self.seq.get('synth_pdf', 0) + 1:04d}.pdf",
                                    "pdf", f"synthetic_{case}", "synthetic", "eval", invoices=[inv.gold],
                                    expected_issues=inv.expected_issues), data)
            made.append((lab, inv))
        # a scanned (image-only, mildly degraded) copy of some clean ones
        clean = [m for m in made if m[1].case == "clean"]
        for lab, inv in clean[: max(1, len(clean) // 3)]:
            pages = [images.degrade(p, "mild", self.rng)
                     for p in images.render_pages((self.ds.root / lab.file).read_bytes(), dpi=200)]
            self.ds.add(Label(self.nid("synth_scan"), f"synthetic/scanned/{lab.id}.pdf", "pdf", "synthetic_scanned_pdf",
                              "synthetic", "eval", invoices=[inv.gold]),
                        images.images_to_pdf(pages, dpi=int(200 * images.DEGRADE_LEVELS["mild"][0])))
        # long invoice spilling over several pages
        long = synthetic.make_invoice(self.rng, "clean", n_items=70)
        data, ranges = synthetic.render_pdf([long.html])
        long.gold.page_start, long.gold.page_end = ranges[0]
        self.ds.add(Label(self.nid("synth_long"), "synthetic/pdf/long_invoice.pdf", "pdf", "synthetic_multipage_invoice",
                          "synthetic", "eval", invoices=[long.gold], notes=f"{ranges[0][1]} pages, 70 line items"), data)
        # several invoices in one PDF
        multi = [synthetic.make_invoice(self.rng, "clean") for _ in range(8)]
        data, ranges = synthetic.render_pdf([m.html for m in multi])
        golds = []
        for m, (s, e) in zip(multi, ranges):
            m.gold.page_start, m.gold.page_end = s, e
            golds.append(m.gold)
        self.ds.add(Label(self.nid("synth_bundle"), "synthetic/pdf/multi_invoice.pdf", "pdf",
                          "synthetic_multi_invoice_pdf", "synthetic", "eval", invoices=golds), data)
        log(f"synthetic invoices: {len(made)} + scans/long/multi")
        return made

    def synthetic_cross(self, made) -> None:
        """PDF <-> PDF: exact re-upload, re-generated copy (same data, new bytes), changed total."""
        clean = [m for m in made if m[1].case == "clean"]
        for i, (lab, inv) in enumerate(clean[: max(3, len(clean) // 3)]):
            kind = ["exact_copy", "same_content", "total_changed"][i % 3]
            src = (self.ds.root / lab.file).read_bytes()
            pid = self.nid("cross_pdf_pdf")
            g = copy.deepcopy(inv.gold)
            if kind == "exact_copy":
                data, status, issues, err = src, "ok", [], None
                note = "byte-identical re-upload: API must return the existing document"
            elif kind == "same_content":
                doc = fitz.open(stream=src, filetype="pdf")
                doc.set_metadata({"title": "Copy", "producer": "Scanner export"})
                data, status, issues, err = doc.tobytes(garbage=1), "ok", ["DUPLICATE_INVOICE"], None
                note = "same invoice, different file bytes"
            else:
                h = inv.html
                new_total = f"{float(g.fields['total']) + 250:.2f}"
                old_txt = synthetic.fmt_amount(synthetic.Decimal(g.fields["total"]), "us")
                variants = [old_txt, old_txt.replace(",", "_").replace(".", ",").replace("_", "."),
                            old_txt.replace(",", " ").replace(".", ",")]
                new = synthetic.Decimal(new_total)
                for v, style in zip(variants, ["us", "eu", "eu_space"]):
                    h = h.replace(f"<b>{v}</b>", f"<b>{synthetic.fmt_amount(new, style)}</b>")
                    h = h.replace(f" {v}</b>", f" {synthetic.fmt_amount(new, style)}</b>")
                data, _ = synthetic.render_pdf([h])
                g.fields["total"] = new_total
                status, issues, err = "ok", ["CROSS_DOC_MISMATCH"], None
                if inv.gold.fields["subtotal"]:
                    issues.append("TOTAL_MISMATCH")
                note = "same invoice number and supplier, total changed by +250"
            self.ds.add(Label(f"{pid}_b", f"cross/pdf_pdf/{pid}/copy.pdf", "pdf", f"cross_pdf_pdf_{kind}", "synthetic",
                              "eval", status, err, invoices=[g], expected_issues=issues, pair_with=lab.id, notes=note),
                        data)
        log("PDF<->PDF pairs done")

    def synthetic_sheets(self, made) -> None:
        golds = [inv.gold for _, inv in made if inv.case == "clean"]
        for name, fmt, cat, fn in [
            ("synth_invoices", "csv", "csv_row_per_invoice", sheets.csv_one_row_per_invoice),
            ("synth_invoices_eu", "csv", "csv_european", sheets.csv_european),
            ("synth_line_items", "xlsx", "xlsx_row_per_line_item", sheets.xlsx_line_items),
            ("synth_messy", "xlsx", "xlsx_messy_layout", sheets.xlsx_messy),
            ("synth_legacy", "xls", "xls_legacy", sheets.xls_legacy),
        ]:
            data, gold = fn(golds)
            self.ds.add(Label(self.nid(f"synth_{fmt}"), f"synthetic/sheets/{name}.{fmt}", fmt, cat, "synthetic",
                              "eval", invoices=gold), data)
        log("synthetic spreadsheets done")

    def corrupted(self) -> None:
        def first(fmt, cat_prefix):
            return next(self.ds.root / l.file for l in self.ds.labels if l.format == fmt and l.category.startswith(cat_prefix))
        good_pdf = first("pdf", "synthetic_clean").read_bytes()
        good_png = first("png", "image_png").read_bytes()
        good_xlsx = first("xlsx", "xlsx_row_per_line_item").read_bytes()
        for c in corrupt.cases(good_pdf, good_png, good_xlsx, self.rng):
            self.ds.add(Label(self.nid("corrupt"), f"corrupt/{c['name']}.{c['ext']}", c["ext"], f"corrupt_{c['name']}",
                              "derived", "eval", c["expect_status"], c["expect_error"]), c["data"])
        log("corrupted files done")


SAMPLE_CATEGORIES = [  # (category, how many) -> committed demo set, synthetic only
    ("synthetic_clean", 3), ("synthetic_scanned_pdf", 1), ("synthetic_total_mismatch", 1),
    ("synthetic_line_items_mismatch", 1), ("synthetic_missing_invoice_number", 1), ("synthetic_no_tax_line", 1),
    ("synthetic_multipage_invoice", 1), ("synthetic_multi_invoice_pdf", 1), ("cross_pdf_pdf_same_content", 1),
    ("cross_pdf_pdf_total_changed", 1), ("csv_row_per_invoice", 1), ("csv_european", 1),
    ("xlsx_row_per_line_item", 1), ("xlsx_messy_layout", 1), ("xls_legacy", 1),
    ("corrupt_truncated", 1), ("corrupt_encrypted", 1), ("corrupt_broken_zip", 1),
]


def export_samples(ds: Dataset, out: Path, rng: random.Random) -> None:
    """Copy a small synthetic-only set (plus PNG/JPG/TIFF renders of synthetic invoices)."""
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    chosen = []
    for cat, n in SAMPLE_CATEGORIES:
        pool = [l for l in ds.labels if l.category == cat and l.source in ("synthetic", "derived")
                and not any(inv.source_id for inv in l.invoices)]
        chosen += pool[:n]
    # include partners of chosen cross pairs
    ids = {l.id for l in chosen}
    chosen += [l for l in ds.labels if l.id in {c.pair_with for c in chosen} and l.id not in ids]
    labels = []
    for lab in chosen:
        name = f"{lab.id}.{lab.format}"
        shutil.copy(ds.root / lab.file, out / name)
        d = asdict(lab)
        d["file"] = name
        labels.append(d)
    # image formats from a synthetic invoice
    src = next(l for l in chosen if l.category == "synthetic_clean")
    pages = images.render_pages((ds.root / src.file).read_bytes(), dpi=200)
    for ext, fmt, img in [("png", "PNG", pages[0]), ("jpg", "JPEG", images.degrade(pages[0], "medium", rng))]:
        (out / f"image_sample.{ext}").write_bytes(images.encode(img, fmt, 40 if fmt == "JPEG" else 85))
        d = asdict(src)
        d.update(id=f"image_sample_{ext}", file=f"image_sample.{ext}", format=ext, category=f"image_{ext}")
        labels.append(d)
    (out / "image_sample.tiff").write_bytes(images.encode_tiff(pages))
    d = asdict(src)
    d.update(id="image_sample_tiff", file="image_sample.tiff", format="tiff", category="image_tiff")
    labels.append(d)
    (out / "labels.json").write_text(json.dumps(labels, indent=2, ensure_ascii=False), encoding="utf-8")
    log(f"samples: {len(labels)} files -> {out}")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--docile", type=Path, default=Path("data/docile"))
    ap.add_argument("--out", type=Path, default=Path("data/generated"))
    ap.add_argument("--samples-out", type=Path, default=None)
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--size", choices=COUNTS, default="full")
    args = ap.parse_args(argv)

    if args.out.exists():
        shutil.rmtree(args.out)
    t0 = time.time()
    ds = Dataset(args.out)
    d = Docile(args.docile)
    b = Builder(d, ds, COUNTS[args.size], args.seed)
    val, train = d.ids("val"), d.ids("train")
    if args.size == "quick":
        val = val[:60]

    made = b.synthetic()
    b.synthetic_cross(made)
    b.synthetic_sheets(made)
    b.docile_pdfs(val)
    b.docile_images(val)
    b.docile_degraded(val)
    b.bundles(val, train)
    b.docile_sheets(val)
    b.docile_cross(val)
    b.corrupted()
    ds.save()
    if args.samples_out:
        export_samples(ds, args.samples_out, random.Random(args.seed))
    log(f"done: {len(ds.labels)} files in {time.time() - t0:.0f}s -> {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
