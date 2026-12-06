"""Tier 1: a stratified sample end to end through the real REST API, worker and LLM.

    docker compose -f docker-compose.yml -f docker-compose.eval.yml up -d
    docker compose exec api python -m evaluation system --reset --max-new-calls 50

The worker runs in LLM_MODE=record: each new answer is saved under fixtures/llm_eval (git-ignored)
and reused on every rerun, so a rerun costs no quota. Files go one at a time, so the measured times
are not inflated by queueing. Values stay in reports/evaluation/private/; the committed CSVs hold
outcome codes only.
"""
from __future__ import annotations

import csv
import json
import shutil
import time
from datetime import datetime
from pathlib import Path

import httpx

from .components import NO_LINE_ITEMS
from .sample import load_labels, sample_ids
from .score import FIELDS, match_invoices, score_invoice

BASE = "http://127.0.0.1:8000"
FINAL = {"completed", "needs_review", "failed"}
EVAL_DIR = Path("fixtures/llm_eval")
DEMO_DIR = Path("fixtures/llm_replay")
QUOTA_MARKS = ("429", "RateLimit", "rate limit", "quota")
POLL_S = 1.0
TIMEOUT_S = 1800


def _n_recorded() -> int:
    return sum(1 for _ in EVAL_DIR.glob("*.json"))


def _secs(a: str | None, b: str | None) -> float | None:
    if not a or not b:
        return None
    return (datetime.fromisoformat(b) - datetime.fromisoformat(a)).total_seconds()


def _stages(jobs: list[dict]) -> dict:
    """Server-side time per stage (sum over that stage's jobs) and the processing wall time."""
    out: dict[str, float] = {}
    for j in jobs:
        s = _secs(j.get("started_at"), j.get("finished_at"))
        if s is not None:
            out[j["stage"]] = round(out.get(j["stage"], 0.0) + s, 3)
    starts = [j["started_at"] for j in jobs if j.get("started_at")]
    ends = [j["finished_at"] for j in jobs if j.get("finished_at")]
    if starts and ends:
        out["_wall"] = round(_secs(min(starts), max(ends)), 3)
    return out


def _as_expected(expect: str, status: str) -> bool:
    if expect == "ok":
        return status in ("completed", "needs_review")
    if expect == "rejected":
        return status == "rejected"
    if expect == "failed":
        return status in ("failed", "rejected")
    return True  # failed_or_review


def run_one(client: httpx.Client, root: Path, lab: dict) -> dict:
    path = root / lab["file"]
    rec = {"id": lab["id"], "category": lab["category"], "format": lab["format"], "source": lab["source"],
           "expect_status": lab["expect_status"], "expected_issues": lab.get("expected_issues") or []}
    before = _n_recorded()
    t0 = time.perf_counter()
    r = client.post("/api/documents", files={"files": (path.name, path.read_bytes())})
    if r.status_code >= 400:
        rec.update(status="rejected", http=r.status_code, error=r.json().get("detail"), seconds=round(time.perf_counter() - t0, 3))
        return rec
    up = r.json()[0]
    rec["doc_id"], rec["duplicate_of"] = up["id"], up.get("duplicate_of")
    while True:
        st = client.get(f"/api/documents/{up['id']}/status").json()
        if st["status"] in FINAL or time.perf_counter() - t0 > TIMEOUT_S:
            break
        time.sleep(POLL_S)
    rec["seconds"] = round(time.perf_counter() - t0, 3)
    det = client.get(f"/api/documents/{up['id']}").json()
    rec.update(status=det["status"], error_code=det.get("error_code"), error=det.get("error"),
               pages=det.get("page_count"), ocr_pages=st.get("ocr_pages"), stages=_stages(det.get("jobs") or []))
    invs = []
    for s in det.get("invoices") or []:
        inv = client.get(f"/api/invoices/{s['id']}").json()
        invs.append({**{f: inv.get(f) for f in FIELDS}, "page_start": inv.get("page_start"),
                     "page_end": inv.get("page_end"), "sheet_name": inv.get("sheet_name"),
                     "needs_review": inv.get("needs_review"), "field_confidence": inv.get("field_confidence"),
                     "line_items": inv.get("line_items") or [],
                     "issues": [{"code": v["code"], "severity": v["severity"], "message": v["message"]}
                                for v in inv.get("validation_errors") or []]})
    rec["invoices"] = invs
    rec["new_llm_calls"] = _n_recorded() - before
    rec["quota_hit"] = any(i["code"] == "EXTRACTION_FAILED" and any(m in i["message"] for m in QUOTA_MARKS)
                           for inv in invs for i in inv["issues"])
    return rec


def score_record(rec: dict, lab: dict) -> dict:
    """Adds per-invoice scores (skipped for quota-hit files: those are 'not scored', never accuracy)."""
    rec["as_expected"] = _as_expected(rec["expect_status"], rec["status"])
    if rec.get("quota_hit") or not lab["invoices"] or rec["status"] in ("rejected", "failed"):
        rec["scores"], rec["spurious"] = [], 0
        if lab["invoices"] and rec["status"] in ("rejected", "failed") and not rec.get("quota_hit"):
            rec["scores"] = [score_invoice(li, None) for li in lab["invoices"]]  # nothing extracted: all missed
        return rec
    labs = [dict(li, page_start=None) if li.get("page_start") is None else li for li in lab["invoices"]]
    if lab.get("category") in NO_LINE_ITEMS:
        labs = [dict(li, line_items=[]) for li in labs]
    pairs, spurious = match_invoices(labs, rec["invoices"])
    rec["scores"] = [score_invoice(li, g) for li, g in pairs]
    rec["spurious"] = len(spurious)
    return rec


def _reset() -> None:
    from sqlalchemy import text

    from app.db import engine
    with engine.begin() as c:
        c.execute(text("TRUNCATE documents RESTART IDENTITY CASCADE"))


def run(a) -> int:
    root = Path(a.data)
    labels = load_labels(root)
    plan = sample_ids(root, a.samples)
    if a.list:
        for i, g in plan:
            print(f"{g:12} {i:32} {labels[i]['category']}")
        print(f"{len(plan)} files")
        return 0
    if not a.reset:
        print("tier 1 needs an empty database: re-run with --reset (deletes every document)")
        return 1
    from app.config import get_settings

    EVAL_DIR.mkdir(parents=True, exist_ok=True)
    for p in DEMO_DIR.glob("*.json"):  # the demo samples' answers are already recorded
        if not (EVAL_DIR / p.name).exists():
            shutil.copy2(p, EVAL_DIR / p.name)
    _reset()
    out = Path(a.out)
    (out / "private").mkdir(parents=True, exist_ok=True)
    jsonl = out / "private" / "system.jsonl"
    start, recs, stop_reason = _n_recorded(), [], None
    headers = {"X-API-Key": get_settings().api_key.get_secret_value()}
    with httpx.Client(base_url=BASE, headers=headers, timeout=120) as client, jsonl.open("w", encoding="utf-8") as fh:
        for n, (i, group) in enumerate(plan, 1):
            if _n_recorded() - start >= a.max_new_calls:
                stop_reason = f"LLM budget of {a.max_new_calls} new calls reached"
                break
            rec = score_record(run_one(client, root, labels[i]), labels[i])
            rec["group"] = group
            recs.append(rec)
            fh.write(json.dumps(rec, ensure_ascii=False, default=str) + "\n")
            fh.flush()
            print(f"  {n}/{len(plan)} {i:30} {rec['status']:12} {rec.get('seconds', 0):7.1f}s "
                  f"new_llm={rec.get('new_llm_calls', 0)}{'  QUOTA' if rec.get('quota_hit') else ''}", flush=True)
            if rec.get("quota_hit"):
                stop_reason = "LLM quota exhausted (429)"
                break
    not_run = [i for i, _ in plan[len(recs):]]
    (out / "private" / "system_run.json").write_text(json.dumps(
        {"planned": len(plan), "run": len(recs), "not_run": not_run, "stop_reason": stop_reason,
         "new_llm_calls": _n_recorded() - start}, indent=1), encoding="utf-8")
    write_outcome_csvs(recs, out)
    print(f"done: {len(recs)}/{len(plan)} files, {_n_recorded() - start} new LLM calls"
          + (f"; stopped: {stop_reason}" if stop_reason else ""))
    return 0


def write_outcome_csvs(recs: list[dict], out: Path) -> None:
    """Committed, value-free view: outcome codes, timings and issue codes only."""
    cols = ["id", "group", "category", "format", "expect_status", "status", "as_expected", "error_code", "http",
            "pages", "ocr_pages", "seconds", "server_seconds", "new_llm_calls", "quota_hit", "label_invoices",
            "extracted_invoices", "spurious", "expected_issues", "raised_issues"]
    with (out / "system_files.csv").open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=cols)
        w.writeheader()
        for r in recs:
            w.writerow({**{c: r.get(c) for c in cols if c in r and not isinstance(r[c], (list, dict))},
                        "server_seconds": (r.get("stages") or {}).get("_wall"),
                        "label_invoices": len(r.get("scores") or []) or None,
                        "extracted_invoices": len(r.get("invoices") or []),
                        "expected_issues": "|".join(r.get("expected_issues") or []),
                        "raised_issues": "|".join(sorted({i["code"] for inv in r.get("invoices") or []
                                                          for i in inv["issues"]}))})
    with (out / "system_fields.csv").open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["id", "group", "category", "invoice", "matched", *FIELDS, "line_f1"])
        for r in recs:
            for n, s in enumerate(r.get("scores") or []):
                w.writerow([r["id"], r["group"], r["category"], n, s["matched"], *(s["fields"][f] for f in FIELDS),
                            s["line_f1"]])
