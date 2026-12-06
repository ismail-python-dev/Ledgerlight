"""python -m evaluation {components|system|report} ...   (see reports/evaluation.md)"""
from __future__ import annotations

import argparse
import sys


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m evaluation")
    sub = ap.add_subparsers(dest="cmd", required=True)

    c = sub.add_parser("components", help="tier 2: full corpus through ingest/OCR/segmentation/sheets/rules (no LLM)")
    c.add_argument("--data", default="/data/generated")
    c.add_argument("--out", default="/reports/evaluation")
    c.add_argument("--workers", type=int, default=3)
    c.add_argument("--limit", type=int)
    c.add_argument("--only", help="regex on category")

    s = sub.add_parser("system", help="tier 1: stratified sample end to end through the REST API and the LLM")
    s.add_argument("--data", default="/data/generated")
    s.add_argument("--samples", default="/samples")
    s.add_argument("--out", default="/reports/evaluation")
    s.add_argument("--reset", action="store_true", help="empty the database first (required)")
    s.add_argument("--max-new-calls", type=int, default=50, help="stop uploading after this many new LLM answers")
    s.add_argument("--list", action="store_true", help="only print the sample")

    r = sub.add_parser("report", help="aggregate both tiers into reports/evaluation/metrics.md")
    r.add_argument("--out", default="/reports/evaluation")

    a = ap.parse_args(argv)
    if a.cmd == "components":
        from .components import run
        run(a.data, a.out, a.workers, a.limit, a.only)
    elif a.cmd == "system":
        from .system import run
        return run(a)
    else:
        from .report import run
        run(a.out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
