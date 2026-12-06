# Evaluation report

Every number below was measured by the harness in `backend/evaluation/` on the labelled dataset described next. The full generated tables are in [evaluation/metrics.md](evaluation/metrics.md), and per-file and per-field outcomes are in the CSVs beside it. The commands to reproduce them are at the end.

## 1. Headline results

The system works reliably end to end:
* every good file was processed and every broken one was handled cleanly;
* spreadsheets and the synthetic digital invoices are extracted perfectly;
* the validation rules catch the planted problems.

**The weak point is real-world scans and photos.** Their accuracy is limited by OCR before the LLM ever sees the text. Many apparent errors on real documents also come from how the reference labels were written, not from the system (section 6).

| What the brief asks | Result | Where measured |
|---|---|---|
| Document success rate | **1,012 / 1,012** files behaved as labelled (processed, or refused/failed cleanly when broken) | Tier 2, all files |
| Failure rate on good files | **0 / 70** good files failed end to end (0%) | Tier 1 |
| Corrupted / unsupported files handled cleanly | **14 / 14** (tier 2); **12 / 12** (tier 1) | both |
| Extraction accuracy, spreadsheets | **100%** on 8 fields over 518 invoices, line-item F1 **1.00**, no LLM needed | Tier 2 |
| Extraction accuracy, PDFs and images (LLM) | Synthetic PDFs **100%** (23 invoices, line-item F1 0.99). Real DocILE PDFs and images **61.5%** (39 invoices from 14 distinct real documents, at every quality level), or **67.6%** when values printed on the page but missing from the label count as correct. Total amount on real documents: 67%. | Tier 1 |
| Invented values (a value where the document has none) | **No invoice number, supplier or customer outside the source text** (blocked by design). 20 values were returned where the label is empty: **19 of them are printed on the page** (gaps in the labels), and 1 is a currency (USD) inferred by the model. | Tier 1 |
| Validation: planted problems caught | **39 / 39** on true values; **11 / 12** end to end | both |
| Validation: false errors on clean invoices | **0 / 62** | Tier 2 |
| Splitting a 1,000-page, 749-invoice PDF | **89.5%** of invoices get exactly the right page range (precision 92.7%); it was **8.5%** before the splitter work | Tier 2 |
| Processing time | Digital PDF ≈ **0.01 s/page** to read. OCR ≈ **1.5–2.7 s/page**. 1,000-page PDF ≈ **10 min** to read and split on 3 CPU workers. End to end with the free LLM ≈ **28 s** median per document (range 6–40 s, almost all of it the free LLM). With a recorded answer it takes 1–5 s. | both |

## 2. Dataset

The brief asks for evaluation on a labelled dataset, so I built one: **1,012 files holding 2,280 labelled invoices** (generator: [datagen/README.md](../datagen/README.md), checked against its own labels by `datagen.verify`).

| Part | Files | Purpose |
|---|---|---|
| **DocILE** validation split (real business documents, human-labelled; [Šimsa et al., ICDAR 2023](https://github.com/rossumai/docile)) | 531 PDFs: the 500 validation documents (about 70% digital, 30% scanned), plus 31 used as the PDF half of PDF↔Excel pairs and in the stress PDF | The real-world accuracy score. Real layouts, from many vendors and in many styles. |
| **Derived from DocILE**, same human labels | 380 | The *same* invoices as PNG/JPG, multi-page TIFF, mild/medium/severe degradation, scan artefacts (Augraphy), image-only "scanner" PDFs. Also a 50-invoice bundle, a **1,000-page / 749-invoice stress PDF** (from the train split, so it never overlaps the dev set), CSV/XLSX/XLS exports, and PDF↔Excel pairs with planted differences. |
| **Synthetic** (Faker, 5 locales) | 87 | Cases with known answers that real data can't supply: planted maths errors, missing fields, future dates, no tax line, a 70-line 3-page invoice, 8 invoices in one PDF, and PDF↔PDF duplicates and mismatches. |
| **Corrupted** | 14 | Empty, truncated, bit-flipped, header-only, encrypted, wrong content for the extension, broken zip, binary CSV, and an unsupported `.docx`. |

Labels follow fixed conventions: amounts with 2 decimals, ISO dates, and ISO-4217 currency. **`null` means "not on the document"**, so returning a value there counts as *invented*. DocILE content is used under its research licence and is never committed. Only outcome codes (correct / wrong / …) leave the machine, and the values stay in git-ignored `reports/evaluation/private/`.

## 3. Method

There are two tiers, because the free LLM allows about 50 calls a day.

* **Tier 2, components (all 1,012 files, no LLM).** Every file goes through the *same* code the worker runs: type detection, PDF text and OCR, image OCR, invoice splitting, spreadsheet column mapping, and the validation rules. It runs in-process. It measures:
  * success and failure per file;
  * OCR confidence, and *findability* (does the labelled value appear in the text we read? This is the ceiling for any extractor);
  * splitting accuracy;
  * spreadsheet extraction accuracy;
  * validation, run on the **true** values, so rule quality is measured apart from extraction quality.
* **Tier 1, end to end (90 files, through the real API, queue, workers and LLM).** A fixed, seeded sample uploaded one file at a time over HTTP, exactly as the web app does. The run polls the status, then scores the final invoices, validation flags and timings. The sample is priority-ordered: demo samples, corrupt files, spreadsheets, a "quality ladder" (5 DocILE invoices, each as PDF, PNG, JPG, mild, medium and severe degradation, scan artefacts and scanned PDF), PDF↔Excel pairs, synthetic planted problems, TIFFs, scanned PDFs, and plain DocILE PDFs. If the quota cuts the run short, the most informative groups are already done. LLM answers are recorded, so a rerun costs nothing.

**Scoring** (`backend/evaluation/score.py`, written separately from the extraction code so it doesn't share the extractor's parser):

| Outcome | Meaning |
|---|---|
| correct | Matches the label, or an accepted variant (e.g. DocILE's alternative vendor-name spellings). Amounts are compared as numbers to the cent, dates as dates, text after folding case and punctuation. |
| correct_null | Both null. |
| wrong | The label has a value and we extracted a different one. |
| missed | The label has a value and we returned null. |
| invented | The label is null and we returned a value: a hallucination. |

*Field accuracy* = (correct + correct_null) / all. *Never invents* = 1 − invented / label-nulls. *Line-item F1* matches line amounts. Extracted invoices are paired with labelled ones by page range or sheet rows.

## 4. Results: end to end (tier 1)

**84 of the 90 planned files** were run through the live stack; the free LLM quota ran out before the last 6 (plain DocILE PDFs, a group already covered). The run used 42 live LLM calls; all other answers were recorded in an earlier pass and replayed. Full tables: [metrics.md, tier 1](evaluation/metrics.md#tier-1--end-to-end-through-the-api-and-the-llm).

### 4.1 Documents

| | files | rate |
|---|---|---|
| Good files processed (`completed` or `needs_review`) | 70 / 70 | 100% |
| Good files that ended `failed` | 0 | 0% |
| Broken or unsupported files refused (415) or failed cleanly | 12 / 12 | 100% |
| Damaged files where any outcome is acceptable (a truncated PDF whose first page survives) | 2 | – |

### 4.2 Extraction accuracy

| Input | invoices | field accuracy | never invents | line-item F1 |
|---|---|---|---|---|
| Spreadsheets (CSV, XLSX, XLS; no LLM) | 492 | **100%** | 100% | 1.00 |
| Synthetic PDFs (digital, scanned, multi-page, bundle) | 23 | **100%** | 100% | 0.99 |
| Real DocILE PDFs and images, every quality level | 39 | **61.5%** | 82.6% (see E4) | 0.57 |
| — the same, excluding severely degraded images | 34 | 65.1% | 80.0% | 0.65 |
| **All invoices** | 554 | 97.3% | 97.8% | 0.92 |

The "all invoices" figure is dominated by spreadsheet rows and should not be read as the LLM's accuracy. On real documents, by field:

| field | accuracy | correct | correct null | wrong | missed | invented |
|---|---|---|---|---|---|---|
| invoice_number | 66.7% | 12 | 14 | 3 | 4 | 6 |
| invoice_date | 61.5% | 16 | 8 | 1 | 14 | 0 |
| supplier_name | 35.9% | 14 | 0 | 18 | 7 | 0 |
| customer_name | 12.8% | 5 | 0 | 23 | 11 | 0 |
| subtotal | 71.8% | 0 | 28 | 0 | 0 | 11 |
| tax | 100% | 0 | 39 | 0 | 0 | 0 |
| total | 66.7% | 26 | 0 | 2 | 11 | 0 |
| currency | 76.9% | 24 | 6 | 0 | 6 | 3 |

The sample is small: 39 invoices from 14 distinct documents. Five of those documents appear 5–6 times, once per quality level. Read it as a diagnosis of *where* errors come from (section 6), not a precise rate.

### 4.3 Quality ladder

These are the same 5 real invoices, read from different inputs:

| Input | field accuracy | never invents |
|---|---|---|
| Original PDF | 65.0% | 73.3% |
| Clean image | 65.6% | 75.0% |
| Mild degradation | 67.5% | 80.0% |
| Medium degradation | 60.0% | 86.7% |
| Severe degradation | **37.5%** | **100%** |
| Scan artefacts | 57.5% | 73.3% |

Accuracy holds steady from the original down to mild degradation, then falls. As quality drops, the system returns *empty* fields more often, not wrong ones: on severe images it invents nothing.

### 4.4 Validation, duplicates and cross-verification

**11 / 12** files with a planted problem were flagged with the expected code:
* total mismatch, line items ≠ subtotal, line maths error, missing invoice number, missing customer and future date: all caught;
* PDF↔PDF duplicate and changed total: both caught;
* PDF↔Excel identical copy, changed total and changed date: all caught;
* PDF↔Excel **changed currency: missed**. The model read a different supplier name on the PDF than the export carries, so the two documents were never matched (E6).

Of the 57 files with no planted problem, 39 went to review, for these reasons:
* missing fields (150): mostly a subtotal or tax that DocILE invoices often don't print, which is only a warning. A missing date or total is an error;
* totals that don't add up (38): some genuinely on the source document, some from a misread amount;
* the quality ladder uploading the same invoice several times, which correctly raises duplicate and mismatch flags (37).

### 4.5 Processing time

| | median | range / p90 |
|---|---|---|
| Upload to final status, live free LLM call | **28 s** per document | 6–40 s (32 timed files) |
| Upload to final status, recorded answer or spreadsheet | 1–4 s | p90 2–11 s |
| Server-side stages without the LLM (ingest + OCR + validate + index) | 1.2 s | p90 3.7 s |

Nearly all end-to-end time is the free LLM's latency and queue. The system's own work takes seconds.

## 5. Results: components (tier 2, all 1,012 files)

### 5.1 Success and failure

**1,012 / 1,012 files behaved as labelled.** Every good file was read, and every broken one was refused or failed with a specific, stable error code:

| Broken file | Outcome |
|---|---|
| empty, truncated (2 of 3), header-only, bit-flipped, random bytes | `failed: empty` / `corrupt` |
| encrypted PDF | `failed: encrypted` (and the UI does not offer a retry) |
| executable / text / PNG renamed to another extension | `failed: type_mismatch` |
| PNG with only a header | `failed: unreadable_image` |
| broken XLSX zip, text saved as `.xlsx` | `failed: unreadable_spreadsheet` |
| `.docx` | `415 rejected: unsupported` (nothing stored) |
| truncated PDF whose first page survives | read what is there: `failed_or_review` is the accepted label |

### 5.2 OCR and reading quality

*Findability* is the share of labelled values whose text actually occurs in what we read. It is the ceiling for extraction, because no model can extract a total the OCR never saw.

| Input (same DocILE invoices) | median s/page | OCR confidence | findability |
|---|---|---|---|
| Digital PDF (text layer) | 0.01 | – | 88.5% |
| PNG | 1.40 | 0.81 | 81.1% |
| JPG | 1.53 | 0.77 | 78.4% |
| Multi-page TIFF | 1.78 | 0.82 | 86.6% |
| Mild degradation | 2.70 | 0.73 | 88.0% |
| Medium degradation | 2.17 | 0.54 | 48.0% |
| Severe degradation | 1.91 | 0.28 | **2.3%** |
| Scan artefacts (Augraphy) | 2.22 | 0.42 | 34.4% |
| Scanned PDF (image-only) | 4.75 | 0.59 | 52.8% |

Even digital PDFs stay below 100%. DocILE labels sometimes hold values written differently from the page (e.g. a vendor name abbreviated on the document), and a few documents are scans inside a PDF. **Medium and severe degradation is where accuracy is lost, and the loss happens before the LLM.** See error E5.

### 5.3 Splitting long PDFs into invoices

A page starts a new invoice on a "Page 1 of N" marker or a different invoice number. Otherwise the page continues the current invoice only if something ties it to that invoice: it is very short, says "continued" or "page 2 of 3", repeats a long reference number from it, or shares at least half its vocabulary (30% while no total has appeared yet).

| File | Invoices | Exactly right page range | Precision | Before the splitter work |
|---|---|---|---|---|
| 1,000-page stress PDF (held out) | 749 | **670 (89.5%)** | 92.7% | 8.5% |
| 50-invoice DocILE bundle | 50 | **48 (96%)** | 98.0% | 8% |
| Synthetic 8-invoice bundle | 8 | **8 (100%)** | 100% | – |
| Dev set: 500 DocILE PDFs chained into one | 500 | 426 (85.2%) | 90.6% | 6.4% |
| Single-invoice files kept whole | 955 | **948 (99.3%)** | – | – |

Of the stress PDF's 749 boundaries, 95.2% are found. The splitter misses 36, merging two invoices, and adds 10 false ones, cutting a multi-page invoice.

### 5.4 Spreadsheets

All 518 invoices in CSV, XLSX and XLS files were mapped **without the LLM** and scored **100% on all 8 fields, line-item F1 1.00, 0 invented**. This covers one row per invoice, one row per line item over several sheets with title rows above the header, European format (`;`, decimal comma, `dd.mm.yyyy`, cp1252), a messy layout and legacy XLS. No table needed the LLM fallback.

### 5.5 Validation rules

The rules ran on the **true** values of every labelled invoice:

* **39 / 39** files with a planted problem were flagged with the expected code: total ≠ subtotal + tax, line items ≠ subtotal, quantity × price ≠ amount, missing invoice number, missing customer, future date, and a PDF↔PDF total change.
* **0 / 62** clean invoices received an error. The 6 "no tax line" invoices get only a `MISSING_FIELD` *warning* for tax, by design: a missing tax line is worth a look but is not wrong.

Duplicate and cross-document checks need other documents in the database, so they are measured end to end in tier 1.

## 6. Error analysis

Every error in the end-to-end run was traced to its cause. Values are not quoted because DocILE content stays private, but the private run log has them.

| # | Error | Count | Cause | What it means |
|---|---|---|---|---|
| E1 | **Severely degraded images: fields missed** | 25 of the 53 misses | OCR recovers almost no text (findability 2.3% in tier 2). | This is an input-quality limit, not an LLM one. The system correctly returns empty fields and sends the invoice to review, inventing **nothing** (never-invents 100% on severe). A better OCR engine or a vision model would be the fix. |
| E2 | **Customer is a different party than the label** | 23 wrong | Most of these invoices are US broadcast-advertising bills. They name an advertiser and a billing agency, and the labels choose one while the model often names the other. In another, the label holds a contact person with the company. | Mostly a definition question ("customer" = bill-to vs client), not a reading error. It is the same across all quality levels of the same invoice, so it is deterministic. A deployment would fix it in the prompt ("customer = bill-to party"). |
| E3 | **Supplier differs from the label** | 18 wrong | Partly label noise (one label holds a signatory's name and title instead of the company, and one holds a station call sign where the page shows its network). Partly real: the model picked a parent or brand name. | Again partly definition. It shows why supplier names are matched loosely (folded, legal suffixes ignored) for duplicate checks. |
| E4 | **"Invented" values that are on the page** | 19 of 20 | DocILE leaves some fields unlabelled even where they are printed. 6 invoice numbers and 11 subtotals were returned and are present in the page text. | These are not hallucinations. The grounding check guarantees that an invoice number, supplier or customer appears in the source text. Only 1 value (a USD currency with no symbol on the page) was truly inferred. |
| E5 | **OCR character confusions** | 5 | O↔0 and 0↔9 in invoice numbers, 1↔2 in a total, 0↔6 in cents, and one letter in a supplier name, all on degraded images. | Amounts with a wrong digit are caught by the arithmetic rules when line items or subtotal disagree, but not when the document lists only a total. |
| E6 | **Cross-verification missed** (PDF↔Excel, changed currency) | 1 | The PDF's supplier was read as a brand name, while the Excel export carries the legal name. Duplicate matching needs both the invoice number and the supplier to match, so the pair was never linked. | This is a trade-off. Matching on number alone would link unrelated invoices that share a short number. Matching on number plus a fuzzy supplier name is a possible improvement. |
| E7 | **Invoice date missed** | 14 | 9 come from two invoices. One of them misses the date even from its digital PDF (no OCR involved), so the cause is the layout or format, not OCR. | Not investigated further. |
| E8 | **Splitter: 36 invoice boundaries missed and 10 false ones** in the 1,000-page PDF; 7 of 955 single-invoice files cut in two | – | The missed boundaries are invoices with no "page 1 of N", no invoice-number label and similar vocabulary to their neighbour. The 7 cut files are 2-page documents whose second page shares neither a number nor enough words with the first. | Before the splitter work, only 8.5% of the stress PDF's invoices got the right page range. Most invoices in the real data carry no "Invoice No:" label, and the first heuristic depended on it. |

**Bugs the evaluation found, all fixed and covered by tests:**

| Found | Fix |
|---|---|
| A renamed spreadsheet saved as `.docx` was accepted, because its content was readable. | The extension must be supported *and* match the content (`ingest/detect.py`). |
| The same bytes uploaded again as `.docx` bypassed that check through the duplicate shortcut. | The type check now runs before the duplicate lookup. |
| A reasoning LLM spent its whole token budget thinking and returned an empty answer; every retry repeated it. | The reasoning budget is capped so the answer always has room (`extract/llm.py`). |
| The splitter assumed every invoice has an "Invoice No:" label (8.5% exact on the stress PDF). | The splitter now uses page-continuity signals (89.5%). |
| The harness scored a PDF↔Excel export before its PDF partner had been uploaded. | The harness now uploads the PDF first, as a real workflow would. The system itself flags both sides once both exist. |

## 7. Limitations

* **Small end-to-end sample.** The free LLM allows about 50 calls a day, so the end-to-end tier covers 90 files, not all 1,012. The tier-2 measurements on all files bound what the full run could reach: reading quality (findability) is the ceiling for LLM extraction.
* **Synthetic and derived data.** Spreadsheets, planted problems and degraded images are generated. They test the logic with known answers but are cleaner than real ERP exports or phone photos. Real-world accuracy is best read from the DocILE rows.
* **DocILE label conventions.** These differ from what a user might want (e.g. the customer may be the billing *or* delivery name). Accepted variants are listed in the labels, and the scoring is strict elsewhere.
* **Processing times.** Measured on one laptop CPU (no GPU) with 2–3 workers. LLM latency depends on the free provider's queue.
* **Splitter tuning.** It was tuned on the 500 DocILE dev documents and confirmed on the held-out stress PDF (train split). It has not been tested on other vendors' batch formats.

## 8. How to reproduce

```bash
python -m datagen.generate --docile data/docile --out data/generated --samples-out samples   # ~3 min
docker compose -f docker-compose.yml -f docker-compose.eval.yml up -d --build
docker compose exec api python -m evaluation components                 # tier 2 (~25 min, 3 workers)
docker compose exec api python -m evaluation system --reset             # tier 1 (LLM; recorded answers are reused)
docker compose exec api python -m evaluation report                     # -> reports/evaluation/metrics.md
docker compose exec api python -m evaluation.segdev stress_0001 bundle_0001   # splitter dev/test scores
```
