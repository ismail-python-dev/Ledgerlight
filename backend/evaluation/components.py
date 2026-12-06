"""Tier 2: every file of the labelled corpus through the same ingest / OCR / segmentation /
spreadsheet-mapping / validation code the worker uses, in-process and without the LLM.

    python -m evaluation components --data /data/generated --out /reports/evaluation [--workers 3]

Writes <out>/private/components.jsonl (with values; git-ignored) and <out>/components_files.csv +
<out>/components_fields.csv (outcome codes only; committed).
"""
from __future__ import annotations

import csv
import json
import re
import time
import traceback
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

from .score import FIELDS, fold, score_invoice

AMOUNT_FIELDS = ("subtotal", "tax", "total")
CROSS_CODES = {"DUPLICATE_INVOICE", "CROSS_DOC_MISMATCH"}  # need other documents: tier 1 measures them
# one row per invoice, no line-item columns: the label's line items (copied from the source invoice)
# are not in the file, so line-item F1 is not scored for these
NO_LINE_ITEMS = {"csv_row_per_invoice", "csv_european", "xls_legacy", "xlsx_messy_layout"}


def amount_variants(v: str) -> set[str]:
    """How an amount may be printed: 1234.50 / 1,234.50 / 1.234,50 / 1 234,50 (folded to digits)."""
    neg = v.startswith("-")
    integer, _, frac = v.lstrip("-").partition(".")
    out = {fold(v)}
    grouped = f"{int(integer):,}"
    for g in (grouped, grouped.replace(",", "."), grouped.replace(",", " ")):
        out.add(fold(f"{g}{frac}"))
    if frac == "00":
        out.add(fold(integer))
    return {("-" if neg else "") + o for o in out}


def findable(label_inv: dict, text: str) -> dict:
    """Share of labelled values that occur in the extracted text: an upper bound for what the
    model can read, independent of the model."""
    t = fold(text)
    found, total = {}, 0
    for f in FIELDS:
        cands = [label_inv["fields"].get(f)] + list(label_inv.get("accept", {}).get(f) or [])
        cands = [c for c in cands if c]
        if not cands or f in ("invoice_date", "currency"):  # formats vary too much to grep for
            continue
        total += 1
        variants = set()
        for c in cands:
            variants |= amount_variants(c) if f in AMOUNT_FIELDS and re.fullmatch(r"-?\d+\.\d\d", c) else {fold(c)}
        found[f] = any(v and v in t for v in variants)
    return {"fields": found, "share": round(sum(found.values()) / total, 4) if total else None}


def _label_fields(inv: dict):
    from app.extract.schema import InvoiceFields
    return InvoiceFields.model_validate({**inv["fields"], "line_items": inv.get("line_items") or []})


def evaluate_file(root: str, lab: dict) -> dict:
    from app.extract.segment import segment_pages
    from app.extract.sheet_mapper import map_table
    from app.ingest import image as image_ingest
    from app.ingest import pdf as pdf_ingest
    from app.ingest.detect import detect_type
    from app.ingest.sheet import parse_spreadsheet
    from app.ingest.types import CorruptFileError, PageText, UnsupportedFileError
    from app.pipeline import error_code_for
    from app.validate.rules import validate_invoice

    path = Path(root) / lab["file"]
    rec = {"id": lab["id"], "category": lab["category"], "format": lab["format"], "source": lab["source"],
           "expect_status": lab["expect_status"], "labelled_invoices": len(lab["invoices"])}
    data = path.read_bytes()
    t0 = time.perf_counter()
    pages: list = []
    tables: list = []
    try:
        ftype = detect_type(data, path.name)
        rec["detected"] = ftype.value
        if ftype.value == "pdf":
            n = pdf_ingest.page_count(data)
            for p in range(1, n + 1):
                try:
                    pages.append(pdf_ingest.extract_page(data, p)[0])
                except CorruptFileError:
                    pages.append(PageText(p, "", "text"))
        elif ftype.is_image:
            pages = image_ingest.extract_image(data)
        else:
            tables = parse_spreadsheet(data, ftype)
        rec["ingest"] = "ok" if (any(p.text.strip() for p in pages) or tables) else "no_text"
    except UnsupportedFileError as e:
        rec["ingest"], rec["error_code"], rec["error"] = "rejected", "unsupported", str(e)[:200]
    except Exception as e:  # noqa: BLE001 - every failure is a measured outcome
        rec["ingest"], rec["error_code"], rec["error"] = "failed", error_code_for(e), str(e)[:200]
    rec["seconds"] = round(time.perf_counter() - t0, 3)
    rec["pages"] = len(pages) or len(tables)
    rec["ocr_pages"] = sum(1 for p in pages if p.method == "ocr")
    confs = [p.ocr_confidence for p in pages if p.ocr_confidence is not None]
    rec["ocr_confidence"] = round(sum(confs) / len(confs), 2) if confs else None

    # text findability + segmentation (PDF / image)
    if pages and lab["invoices"] and lab["invoices"][0].get("page_start") is not None:
        by_no = {p.page_no: p.text for p in pages}
        rec["findability"] = []
        for inv in lab["invoices"]:
            text = "\n".join(by_no.get(n, "") for n in range(inv["page_start"], (inv["page_end"] or inv["page_start"]) + 1))
            rec["findability"].append(findable(inv, text))
        nonempty = {p.page_no for p in pages if p.text.strip()}
        pred = {(a, b) for a, b in segment_pages(pages) if any(n in nonempty for n in range(a, b + 1))}
        gold = {(i["page_start"], i["page_end"] or i["page_start"]) for i in lab["invoices"]}
        rec["segments"] = {"gold": len(gold), "predicted": len(pred), "exact": len(pred & gold)}

    # spreadsheets: deterministic column mapping, scored like the LLM
    if tables:
        rec["sheet_scores"], rec["llm_fallback_tables"] = [], 0
        for t in tables:
            labs = [i for i in lab["invoices"] if (i.get("sheet") or t.sheet) == t.sheet] if len(tables) > 1 else lab["invoices"]
            mapped = map_table(t)
            if mapped is None:
                rec["llm_fallback_tables"] += 1
                continue
            from .score import match_invoices
            got = [m.model_dump(mode="json") for m in mapped]
            pairs, spurious = match_invoices([dict(i, page_start=None) for i in labs], got)
            if lab["category"] in NO_LINE_ITEMS:
                pairs = [(dict(li, line_items=[]), g) for li, g in pairs]
            rec["sheet_scores"] += [dict(score_invoice(li, g), got=g, expected=li["fields"]) for li, g in pairs]
            rec["sheet_spurious"] = rec.get("sheet_spurious", 0) + len(spurious)

    # validation rules on the gold values of synthetic invoices (perfect extraction assumed)
    if lab["source"] == "synthetic" and lab["invoices"]:
        expected = set(lab.get("expected_issues") or []) - CROSS_CODES
        raised, errors = set(), set()
        for inv in lab["invoices"]:
            issues = validate_invoice(_label_fields(inv))
            raised |= {i.code for i in issues}
            errors |= {i.code for i in issues if i.severity == "error"}
        rec["validation"] = {"expected": sorted(expected), "raised": sorted(raised), "errors": sorted(errors)}
    return rec


def _outcome_ok(rec: dict) -> bool:
    exp, got = rec["expect_status"], rec["ingest"]
    if exp == "ok":
        return got == "ok"
    if exp == "rejected":
        return got == "rejected"
    if exp == "failed":
        return got in ("failed", "rejected", "no_text")
    return True  # failed_or_review: partial recovery or failure are both acceptable


def run(data: str, out: str, workers: int = 3, limit: int | None = None, only: str | None = None) -> Path:
    root = Path(data)
    labels = [json.loads(p.read_text(encoding="utf-8")) for p in sorted((root / "labels").glob("*.json"))]
    if only:
        labels = [lab for lab in labels if re.search(only, lab["category"])]
    labels.sort(key=lambda lab: lab["category"] == "pdf_large_stress")  # the 1000-page file last
    if limit:
        labels = labels[:limit]
    outdir = Path(out)
    (outdir / "private").mkdir(parents=True, exist_ok=True)
    jsonl = outdir / "private" / "components.jsonl"
    # a partial rerun (--only / --limit) replaces just those files' records and keeps the rest
    ids = {lab["id"] for lab in labels}
    kept = [line for line in jsonl.read_text(encoding="utf-8").splitlines()
            if line.strip() and json.loads(line)["id"] not in ids] if (only or limit) and jsonl.exists() else []
    done = 0
    t0 = time.time()
    with ProcessPoolExecutor(max_workers=workers) as pool, jsonl.open("w", encoding="utf-8") as fh:
        for line in kept:
            fh.write(line + "\n")
        futs = {pool.submit(evaluate_file, str(root), lab): lab for lab in labels}
        for fut in as_completed(futs):
            lab = futs[fut]
            try:
                rec = fut.result()
            except Exception:  # noqa: BLE001 - a harness crash on one file must not lose the run
                rec = {"id": lab["id"], "category": lab["category"], "format": lab["format"],
                       "expect_status": lab["expect_status"], "ingest": "harness_error",
                       "error": traceback.format_exc()[-400:]}
            rec["as_expected"] = _outcome_ok(rec) if "ingest" in rec else False
            fh.write(json.dumps(rec, ensure_ascii=False, default=str) + "\n")
            fh.flush()
            done += 1
            if done % 25 == 0 or done == len(labels):
                print(f"  {done}/{len(labels)} files, {time.time() - t0:.0f}s", flush=True)
    write_outcome_csvs(jsonl, outdir)
    return jsonl


def write_outcome_csvs(jsonl: Path, outdir: Path) -> None:
    """Committed, value-free view of the run (DocILE content stays in private/)."""
    recs = [json.loads(line) for line in jsonl.read_text(encoding="utf-8").splitlines() if line.strip()]
    recs.sort(key=lambda r: r["id"])
    cols = ["id", "category", "format", "expect_status", "ingest", "as_expected", "error_code", "pages",
            "ocr_pages", "ocr_confidence", "seconds", "findability", "seg_gold", "seg_predicted", "seg_exact",
            "llm_fallback_tables", "validation_expected", "validation_raised"]
    with (outdir / "components_files.csv").open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=cols)
        w.writeheader()
        for r in recs:
            fa = [f["share"] for f in r.get("findability") or [] if f["share"] is not None]
            seg = r.get("segments") or {}
            val = r.get("validation") or {}
            w.writerow({**{c: r.get(c) for c in cols if c in r},
                        "findability": round(sum(fa) / len(fa), 4) if fa else None,
                        "seg_gold": seg.get("gold"), "seg_predicted": seg.get("predicted"), "seg_exact": seg.get("exact"),
                        "validation_expected": "|".join(val.get("expected", [])) if val else None,
                        "validation_raised": "|".join(val.get("raised", [])) if val else None})
    with (outdir / "components_fields.csv").open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["id", "invoice", *FIELDS, "line_f1"])
        for r in recs:
            for n, s in enumerate(r.get("sheet_scores") or []):
                w.writerow([r["id"], n, *(s["fields"][f] for f in FIELDS), s["line_f1"]])
