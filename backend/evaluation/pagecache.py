"""Cache the read text of labelled PDFs/images (private: DocILE content) for splitter development.

    python -m evaluation.pagecache --only "^(docile_pdf|pdf_multi_invoice_bundle)$"
Writes /reports/evaluation/private/pages/<id>.json = [{"page_no", "text", "method"}].
"""
from __future__ import annotations

import argparse
import json
import re
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

ROOT = Path("/data/generated")
OUT = Path("/reports/evaluation/private/pages")


def read(lab: dict) -> str:
    from app.ingest import image as image_ingest
    from app.ingest import pdf as pdf_ingest
    out = OUT / f"{lab['id']}.json"
    if out.exists():
        return lab["id"]
    data = (ROOT / lab["file"]).read_bytes()
    if lab["format"] == "pdf":
        pages = [pdf_ingest.extract_page(data, p)[0] for p in range(1, pdf_ingest.page_count(data) + 1)]
    else:
        pages = image_ingest.extract_image(data)
    out.write_text(json.dumps([{"page_no": p.page_no, "text": p.text, "method": p.method} for p in pages]),
                   encoding="utf-8")
    return lab["id"]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", required=True)
    ap.add_argument("--workers", type=int, default=3)
    a = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    labs = [json.loads(p.read_text(encoding="utf-8")) for p in sorted((ROOT / "labels").glob("*.json"))]
    labs = [lab for lab in labs if re.search(a.only, lab["category"])]
    with ProcessPoolExecutor(a.workers) as pool:
        for n, _ in enumerate(pool.map(read, labs), 1):
            if n % 50 == 0 or n == len(labs):
                print(f"  {n}/{len(labs)}", flush=True)


if __name__ == "__main__":
    main()
