"""Aggregate both tiers into reports/evaluation/metrics.md (generated; numbers only, no DocILE values).

    docker compose exec api python -m evaluation report
"""
from __future__ import annotations

import json
import statistics
from collections import Counter, defaultdict
from pathlib import Path

from .score import FIELDS, summarize

QUALITY = {  # tier-1/2 category -> reading group, in display order
    "synthetic_clean": "synthetic PDF", "synthetic_total_mismatch": "synthetic PDF",
    "synthetic_line_math_error": "synthetic PDF", "synthetic_missing_invoice_number": "synthetic PDF",
    "synthetic_future_date": "synthetic PDF", "synthetic_missing_customer": "synthetic PDF",
    "synthetic_line_items_mismatch": "synthetic PDF", "synthetic_no_tax_line": "synthetic PDF",
    "synthetic_multipage_invoice": "synthetic PDF", "synthetic_multi_invoice_pdf": "synthetic PDF",
    "cross_pdf_pdf_exact_copy": "synthetic PDF", "cross_pdf_pdf_same_content": "synthetic PDF",
    "cross_pdf_pdf_total_changed": "synthetic PDF",
    "synthetic_scanned_pdf": "scanned PDF", "pdf_degraded_scan": "scanned PDF",
    "docile_pdf": "DocILE PDF", "cross_pdf_excel_source": "DocILE PDF",
    "image_png": "image clean", "image_jpg": "image clean", "image_tiff_multipage": "image TIFF",
    "image_degraded_mild": "image mild", "image_degraded_medium": "image medium",
    "image_degraded_severe": "image severe", "image_scan_artefacts": "image scan artefacts",
}
ORDER = ["synthetic PDF", "DocILE PDF", "scanned PDF", "image clean", "image TIFF", "image mild", "image medium",
         "image severe", "image scan artefacts", "spreadsheet"]
LADDER = ["DocILE PDF", "image clean", "image mild", "image medium", "image severe", "image scan artefacts",
          "scanned PDF"]


def group_of(cat: str, fmt: str) -> str:
    if fmt in ("csv", "xls", "xlsx"):
        return "spreadsheet"
    return QUALITY.get(cat, "other")


def _load(p: Path) -> list[dict]:
    return [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines() if x.strip()] if p.exists() else []


def _pct(x) -> str:
    return "–" if x is None else f"{100 * x:.1f}%"


def _q(xs: list[float], q: float) -> float | None:
    xs = sorted(x for x in xs if x is not None)
    if not xs:
        return None
    return xs[min(len(xs) - 1, round(q * (len(xs) - 1)))]


def _s(x) -> str:
    return "–" if x is None else (f"{x:.2f}" if x < 10 else f"{x:.1f}")


def _table(head: list[str], rows: list[list]) -> list[str]:
    out = ["| " + " | ".join(head) + " |", "|" + "|".join("---" for _ in head) + "|"]
    out += ["| " + " | ".join(str(c) for c in r) + " |" for r in rows]
    return out + [""]


# --- tier 1 ------------------------------------------------------------------------------------
def tier1(recs: list[dict], run: dict) -> list[str]:
    L = ["## Tier 1 — end to end through the API and the LLM", ""]
    if not recs:
        return L + ["Not run yet.", ""]
    L += [f"Files run: **{len(recs)}** of {run.get('planned', '?')} planned"
          + (f" (stopped: {run['stop_reason']})" if run.get("stop_reason") else "")
          + f". New LLM calls in this run: {run.get('new_llm_calls', '?')}.", ""]

    # documents
    ok = [r for r in recs if r["expect_status"] == "ok"]
    bad = [r for r in recs if r["expect_status"] in ("failed", "rejected")]
    fr = [r for r in recs if r["expect_status"] == "failed_or_review"]
    quota = [r for r in recs if r.get("quota_hit")]
    real_fail = [r for r in ok if r["status"] == "failed"]
    L += ["### Documents", ""]
    L += _table(["", "files", "rate"], [
        ["Good files processed (completed or needs review)", f"{len(ok) - len(real_fail)}/{len(ok)}",
         _pct((len(ok) - len(real_fail)) / len(ok) if ok else None)],
        ["Real failures (good file ended `failed`)", len(real_fail), _pct(len(real_fail) / len(ok) if ok else None)],
        ["Broken/unsupported files refused or failed cleanly", f"{sum(r['as_expected'] for r in bad)}/{len(bad)}",
         _pct(sum(r["as_expected"] for r in bad) / len(bad) if bad else None)],
        ["Damaged-but-maybe-readable files (any outcome accepted)", len(fr), ""],
        ["Not scored: LLM quota ran out", len(quota), ""],
    ])
    st = Counter((r["expect_status"], r["status"]) for r in recs)
    L += ["Expected vs actual status:", ""] + _table(["expected", "actual", "files"],
                                                     [[e, a, n] for (e, a), n in sorted(st.items())])

    # accuracy
    rows_by_group: dict[str, list[dict]] = defaultdict(list)
    all_rows, spurious = [], 0
    for r in recs:
        g = group_of(r["category"], r["format"])
        for s in r.get("scores") or []:
            rows_by_group[g].append(s)
            all_rows.append(s)
        spurious += r.get("spurious") or 0
    if all_rows:
        tot = summarize(all_rows)
        missed_inv = sum(1 for s in all_rows if not s["matched"])
        L += ["### Extraction accuracy (field level)", "",
              f"Invoices scored: **{tot['invoices']}** · field accuracy **{_pct(tot['overall']['accuracy'])}** · "
              f"never invents **{_pct(tot['never_invents'])}** · line-item F1 **{_s(tot['line_f1'])}** · "
              f"label invoices with no extracted match: {missed_inv} · extra (spurious) invoices: {spurious}", ""]
        L += _table(["field", "n", "accuracy", "correct", "correct null", "wrong", "missed", "invented"],
                    [[f, p["n"], _pct(p["accuracy"]), p["correct"], p["correct_null"], p["wrong"], p["missed"],
                      p["invented"]] for f, p in tot["per_field"].items()])
        L += ["By input group:", ""]
        L += _table(["group", "invoices", "field accuracy", "never invents", "line F1", *FIELDS],
                    [[g, (s := summarize(rows_by_group[g]))["invoices"], _pct(s["overall"]["accuracy"]),
                      _pct(s["never_invents"]), _s(s["line_f1"]),
                      *(_pct(s["per_field"].get(f, {}).get("accuracy")) for f in FIELDS)]
                     for g in ORDER + ["other"] if rows_by_group.get(g)])
        # quality ladder: same invoices, different input quality
        lad = defaultdict(list)
        for r in recs:
            if r.get("group") == "ladder":
                lad[group_of(r["category"], r["format"])] += r.get("scores") or []
        if lad:
            L += ["Quality ladder — the same DocILE invoices read from different input qualities:", ""]
            L += _table(["input", "invoices", "field accuracy", "never invents", "median seconds"],
                        [[g, (s := summarize(lad[g]))["invoices"], _pct(s["overall"]["accuracy"]),
                          _pct(s["never_invents"]),
                          _s(_q([r["seconds"] for r in recs if r.get("group") == "ladder"
                                 and group_of(r["category"], r["format"]) == g], 0.5))]
                         for g in LADDER if lad.get(g)])

    # validation
    exp_files = [r for r in recs if r["expected_issues"] and r["status"] not in ("rejected", "failed")
                 and not r.get("quota_hit")]
    if exp_files:
        rows = []
        for r in exp_files:
            raised = {i["code"] for inv in r.get("invoices") or [] for i in inv["issues"]}
            rows.append([r["id"], r["category"], ", ".join(r["expected_issues"]),
                         "yes" if set(r["expected_issues"]) <= raised else "**no**"])
        hit = sum(1 for x in rows if x[3] == "yes")
        L += ["### Validation on planted problems", "", f"Planted problems flagged: **{hit}/{len(rows)}** files.", ""]
        L += _table(["file", "category", "expected issue(s)", "flagged"], rows)
    clean = [r for r in recs if not r["expected_issues"] and r["expect_status"] == "ok"
             and r["status"] in ("completed", "needs_review") and not r.get("quota_hit")]
    if clean:
        codes = Counter(i["code"] for r in clean for inv in r.get("invoices") or [] for i in inv["issues"]
                        if i["severity"] == "error")
        review = sum(1 for r in clean if r["status"] == "needs_review")
        L += [f"Files with no planted problem: {len(clean)}; sent to review: {review}. "
              "Error codes raised on them (the ladder uploads the same invoice several times, so "
              "DUPLICATE_INVOICE / CROSS_DOC_MISMATCH there are expected):", ""]
        L += _table(["code", "times"], [[c, n] for c, n in codes.most_common()]) if codes else ["none", ""]

    # timing
    done = [r for r in recs if r["status"] in ("completed", "needs_review")]
    if done:
        L += ["### Processing time (one file at a time, wall clock from upload to final status)", ""]
        rows = []
        by = defaultdict(list)
        for r in done:
            by[(r["format"], "new LLM call" if r.get("new_llm_calls") else "cached/no LLM")].append(r)
        for (fmt, kind), rs in sorted(by.items()):
            per_page = [r["seconds"] / r["pages"] for r in rs if r.get("pages")]
            rows.append([fmt, kind, len(rs), _s(_q([r["seconds"] for r in rs], .5)), _s(_q([r["seconds"] for r in rs], .9)),
                         _s(_q(per_page, .5))])
        L += _table(["format", "LLM answer", "files", "median s", "p90 s", "median s/page"], rows)
        stages = defaultdict(list)
        for r in done:
            for k, v in (r.get("stages") or {}).items():
                stages[k].append(v)
        L += ["Server-side time per stage (summed over a document's jobs):", ""]
        L += _table(["stage", "documents", "median s", "p90 s"],
                    [[k, len(v), _s(_q(v, .5)), _s(_q(v, .9))] for k, v in sorted(stages.items())])
    return L


# --- tier 2 ------------------------------------------------------------------------------------
def tier2(recs: list[dict]) -> list[str]:
    L = ["## Tier 2 — full corpus through ingestion, OCR, segmentation, sheet mapping and rules (no LLM)", ""]
    if not recs:
        return L + ["Not run yet.", ""]
    L += [f"Files: **{len(recs)}**. Behaved as labelled: **{sum(r.get('as_expected', False) for r in recs)}/{len(recs)}**.", ""]
    by = defaultdict(list)
    for r in recs:
        by[r["category"]].append(r)
    L += _table(["category", "files", "as labelled", "ingest outcomes", "median s", "median s/page", "OCR conf.",
                 "findability"],
                [[c, len(rs), sum(r.get("as_expected", False) for r in rs),
                  ", ".join(f"{k} {v}" for k, v in Counter(r.get("ingest") for r in rs).most_common()),
                  _s(_q([r.get("seconds") for r in rs], .5)),
                  _s(_q([r["seconds"] / r["pages"] for r in rs if r.get("pages")], .5)),
                  _s(_q([r.get("ocr_confidence") for r in rs], .5)),
                  _pct(statistics.mean(v) if (v := [f["share"] for r in rs for f in r.get("findability") or [] if f["share"] is not None]) else None
                       if any(r.get("findability") for r in rs) else None)]
                 for c, rs in sorted(by.items())])
    L += ["*Findability* = mean share of labelled values whose text occurs in what we read from the page "
          "(an upper bound on what any model could extract from that text).", ""]
    unexpected = [r for r in recs if not r.get("as_expected")]
    if unexpected:
        L += ["Files that did not behave as labelled:", ""]
        L += _table(["file", "category", "expected", "got", "error code"],
                    [[r["id"], r["category"], r["expect_status"], r.get("ingest"), r.get("error_code") or ""]
                     for r in unexpected])
    # findability by field and group
    fb = defaultdict(lambda: defaultdict(list))
    for r in recs:
        g = group_of(r["category"], r["format"])
        for f in r.get("findability") or []:
            for k, v in f["fields"].items():
                fb[g][k].append(v)
    if fb:
        fs = [f for f in FIELDS if f not in ("invoice_date", "currency")]
        L += ["Findability by field (share of labelled values present in the read text):", ""]
        L += _table(["group", *fs], [[g, *(_pct(sum(fb[g][f]) / len(fb[g][f])) if fb[g][f] else "–" for f in fs)]
                                     for g in ORDER if g in fb])
    seg = [r for r in recs if r.get("segments") and r["segments"]["gold"] > 1]
    if seg:
        L += ["### Splitting multi-invoice files", ""]
        L += _table(["file", "category", "invoices (label)", "invoices found", "exact page ranges", "precision", "recall"],
                    [[r["id"], r["category"], s["gold"], s["predicted"], s["exact"],
                      _pct(s["exact"] / s["predicted"] if s["predicted"] else None), _pct(s["exact"] / s["gold"])]
                     for r in seg for s in [r["segments"]]])
    single = [r for r in recs if r.get("segments") and r["segments"]["gold"] == 1]
    if single:
        n1 = sum(1 for r in single if r["segments"]["predicted"] == 1 and r["segments"]["exact"] == 1)
        L += [f"Single-invoice PDFs/images kept whole (not split): **{n1}/{len(single)}**.", ""]
    sheet_rows = [s for r in recs for s in r.get("sheet_scores") or []]
    if sheet_rows:
        s = summarize(sheet_rows)
        fb_tables = sum(r.get("llm_fallback_tables") or 0 for r in recs)
        L += ["### Spreadsheets (deterministic column mapping, no LLM)", "",
              f"Invoices scored: {s['invoices']} · field accuracy **{_pct(s['overall']['accuracy'])}** · never invents "
              f"{_pct(s['never_invents'])} · line F1 {_s(s['line_f1'])} · tables sent to the LLM fallback: {fb_tables} · "
              f"spurious invoices: {sum(r.get('sheet_spurious') or 0 for r in recs)}", ""]
        L += _table(["field", "accuracy", "wrong", "missed", "invented"],
                    [[f, _pct(p["accuracy"]), p["wrong"], p["missed"], p["invented"]] for f, p in s["per_field"].items()])
    val = [r for r in recs if r.get("validation")]
    if val:
        rows, hit, quiet, nclean = [], 0, 0, 0
        cats = defaultdict(lambda: [0, 0])
        for r in val:
            exp, got = set(r["validation"]["expected"]), set(r["validation"]["raised"])
            if exp:
                ok_ = exp <= got
                hit += ok_
                cats[r["category"]][0] += ok_
                cats[r["category"]][1] += 1
            else:
                nclean += 1
                errs = set(r["validation"].get("errors", got))
                quiet += not errs
                if got:
                    rows.append([r["id"], r["category"], ", ".join(sorted(errs)) or "–",
                                 ", ".join(sorted(got - errs)) or "–"])
        n_exp = sum(v[1] for v in cats.values())
        L += ["### Validation rules on the true values (perfect extraction assumed)", "",
              f"Planted problems detected: **{hit}/{n_exp}** files · clean invoices with no error raised: "
              f"**{quiet}/{nclean}**", ""]
        L += _table(["planted problem", "detected"], [[c, f"{a}/{b}"] for c, (a, b) in sorted(cats.items())])
        if rows:
            L += ["Issues raised on clean labelled invoices:", ""] + _table(["file", "category", "errors", "warnings"], rows)
    return L


def run(out: str) -> Path:
    outdir = Path(out)
    priv = outdir / "private"
    sys_recs = _load(priv / "system.jsonl")
    run_info = json.loads((priv / "system_run.json").read_text(encoding="utf-8")) if (priv / "system_run.json").exists() else {}
    comp = _load(priv / "components.jsonl")
    lines = ["# Evaluation metrics (generated)", "",
             "Generated by `python -m evaluation report` from the raw runs. Do not edit by hand; "
             "see `reports/evaluation.md` for the method and the analysis.", ""]
    lines += tier1(sys_recs, run_info) + tier2(comp)
    p = outdir / "metrics.md"
    p.write_text("\n".join(lines), encoding="utf-8")
    print(f"wrote {p}")
    return p
