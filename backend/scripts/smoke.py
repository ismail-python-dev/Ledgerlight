"""End-to-end smoke test against a running stack (real worker, broker, storage).

    docker compose exec api python -m scripts.smoke
Exits 1 on failure. With LLM_MODE=live it makes 2 LLM calls (PDF + PNG; the CSV needs none).
"""
from __future__ import annotations

import os
import sys
import tempfile
import time
from pathlib import Path

import httpx

URL = os.environ.get("API_URL", "http://localhost:8000")
KEY = os.environ["API_KEY"]
TIMEOUT_S = 240
TERMINAL = ("completed", "needs_review", "failed")


def main() -> int:
    from tests.factories import main as make_files
    out = Path(tempfile.mkdtemp(prefix="smoke-"))
    sys.argv = ["factories", "--out", str(out)]
    make_files()
    c = httpx.Client(base_url=URL, headers={"X-API-Key": KEY}, timeout=60)

    for _ in range(30):
        try:
            if c.get("/health").status_code == 200:
                break
        except httpx.HTTPError:
            pass
        time.sleep(2)
    else:
        print("SMOKE FAIL: /health never became ok")
        return 1

    files = [("files", (p.name, p.read_bytes())) for p in sorted(out.iterdir())]
    t0 = time.time()
    r = c.post("/api/documents", files=files)
    r.raise_for_status()
    docs = r.json()
    print("uploaded:", [(d["filename"], d["id"], d["status"]) for d in docs])

    pending = {d["id"] for d in docs if d["status"] not in TERMINAL}
    while pending and time.time() - t0 < TIMEOUT_S:
        for doc_id in list(pending):
            s = c.get(f"/api/documents/{doc_id}/status").json()
            if s["status"] in TERMINAL:
                pending.discard(doc_id)
                print(f"  doc {doc_id}: {s['status']} pages {s['pages_done']}/{s['pages_total']} "
                      f"after {time.time() - t0:.1f}s {s['error'] or ''}")
        time.sleep(1)
    if pending:
        print("SMOKE FAIL: still processing after", TIMEOUT_S, "s:", pending)
        return 1

    ok = True
    for d in docs:
        detail = c.get(f"/api/documents/{d['id']}").json()
        if detail["status"] == "failed" or not detail["invoices"]:
            print("SMOKE FAIL:", d["filename"], detail["status"], detail["error"])
            ok = False
        for inv in detail["invoices"]:
            print(f"  {d['filename']}: {inv['invoice_number']} | {inv['supplier_name']} | {inv['total']} "
                  f"{inv['currency']} | review={inv['needs_review']}")
    hits = c.get("/api/search", params={"q": "acme"}).json()
    print("search 'acme':", len(hits), "hits")
    ok = ok and bool(hits)
    print("SMOKE OK" if ok else "SMOKE FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
