"""Process every file in samples/ through the running stack and report the outcome.

With LLM_MODE=record on the api/worker, each new LLM answer is saved under fixtures/llm_replay/,
so the same files later process with LLM_MODE=replay (no key needed: the reviewer demo and e2e tests).

    docker compose exec api python -m scripts.record_samples
"""
from __future__ import annotations

import os
import sys
import time
from pathlib import Path

import httpx

URL = os.environ.get("API_URL", "http://localhost:8000")
SAMPLES = Path(os.environ.get("SAMPLES_DIR", "/samples"))
TERMINAL = {"completed", "needs_review", "failed"}


def main() -> int:
    c = httpx.Client(base_url=URL, headers={"X-API-Key": os.environ["API_KEY"]}, timeout=120)
    files = sorted(p for p in SAMPLES.iterdir() if p.suffix != ".json")
    ids: dict[str, int] = {}
    for p in files:  # one request per file, like the web app
        r = c.post("/api/documents", files=[("files", (p.name, p.read_bytes()))])
        if r.status_code != 202:
            print(f"{p.name}: rejected ({r.status_code}) {r.text[:80]}")
            continue
        item = r.json()[0]
        if item["id"]:
            ids[p.name] = item["id"]
    pending, t0 = dict(ids), time.time()
    while pending and time.time() - t0 < 900:
        for name, doc_id in list(pending.items()):
            if c.get(f"/api/documents/{doc_id}/status").json()["status"] in TERMINAL:
                pending.pop(name)
        time.sleep(2)
    problems = 0
    print(f"\n{'file':34s} {'status':13s} invoices  notes")
    for name, doc_id in ids.items():
        d = c.get(f"/api/documents/{doc_id}").json()
        failed_extract = sum(1 for i in d["invoices"] if i["top_issue"] and "automatic extraction failed" in i["top_issue"].lower())
        problems += failed_extract + (name in pending)
        note = "STILL RUNNING" if name in pending else (f"{failed_extract} extraction failed" if failed_extract else (d["error"] or ""))
        print(f"{name:34s} {d['status']:13s} {len(d['invoices']):8d}  {note}")
    print(f"\n{len(ids)} files, {problems} problems, {time.time() - t0:.0f}s")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
