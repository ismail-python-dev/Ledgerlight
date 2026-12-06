# Test results

Run on 2026-12-07 against commit `delivery` (before the merge into `main`), on a Windows 11 laptop (CPU only) running Docker Desktop.

| Suite | Tool | Result | Time |
|---|---|---|---|
| Backend unit + integration | pytest (in the `api` container: Python 3.11.18, Tesseract 5.5.0, PostgreSQL 16 + pgvector, SeaweedFS) | **248 passed, 0 failed** | 74 s |
| Frontend unit + component | vitest + Testing Library (jsdom) | **77 passed, 0 failed** (11 files) | 20 s |
| Browser end to end | Playwright (Chromium) against the running Docker stack, `LLM_MODE=replay` | **6 passed, 0 failed** | 29 s |
| Static checks | `tsc --noEmit`, `eslint` | clean | – |
| Demo samples smoke run | `scripts.record_samples`: all 24 files in `samples/` through the live stack | **24 files, 0 problems** | 64 s |

Measured accuracy, success and failure rates and timings on the labelled dataset are in the **[evaluation report](evaluation.md)**. This page covers the automated tests.

## How the tests run

* **No network, no API key.** LLM calls are served from recorded real answers (`LLM_MODE=replay`, `backend/fixtures/llm_replay/`), so the AI-extraction tests are fast and give the same result every run. A fake transport covers the LLM client's retry and error paths.
* **Real infrastructure.** Backend tests use real PostgreSQL, real object storage and real Tesseract inside the container, with their own database (`invoices_test`) and bucket (`test-documents`), so dev data is never touched. Celery runs eagerly (synchronously) in the tests.
* **Test inputs are generated in the test** with PyMuPDF, Pillow, openpyxl and xlwt: digital and scanned PDFs, images, multi-sheet workbooks and broken files (`backend/tests/factories.py`).

## Backend: coverage of what the brief asks to test

| Brief: "tests for …" | Test files | Tests | What is checked (examples) |
|---|---|---|---|
| **Document processing** | `test_detect.py`, `test_ingest_pdf.py`, `test_pipeline.py`, `test_segment.py` | 19 + 8 + 15 + 12 | File type by extension *and* magic bytes; renamed or unsupported files refused even when readable. Digital PDF text layer; multi-page PDFs. The full pipeline from upload to stored invoice; duplicate uploads are idempotent. Splitting multi-invoice PDFs (labelled and unlabelled invoices, "continued" pages, cover pages). |
| **OCR** | `test_ingest_image.py`, `test_ingest_pdf.py` | 5 + (part of 8) | PNG/JPG/TIFF (multi-frame) read with Tesseract after preprocessing; scanned PDF pages with no text layer are rendered and OCR'd; OCR confidence recorded. |
| **Spreadsheet parsing** | `test_ingest_sheet.py`, `test_sheet_mapper.py` | 7 + 8 | XLSX/XLS/CSV; multiple sheets; title rows above the header; European number formats; one row per invoice vs one row per line item; summary and note rows ignored; unknown headers fall back to the LLM; a mapped table makes no LLM call. |
| **AI extraction** | `test_llm.py`, `test_schema.py` | 12 + 38 | Record/replay; retry on timeouts and bad answers; non-retryable errors surface. JSON is validated against the schema; amounts, dates (several locales) and currencies are normalised. **Grounding: a value not present in the source text becomes null**, so it is never invented. |
| **Validation** | `test_rules.py`, `test_cross.py` | 15 + 6 | Missing fields; negative or zero amounts; future date; subtotal + tax ≠ total; line items ≠ subtotal; quantity × price ≠ amount; tax > subtotal; review flag on errors and low confidence. Duplicate vs cross-document mismatch; supplier names matched ignoring legal suffixes; different supplier not matched. |
| **API endpoints** | `test_api.py`, `test_frontend_api.py` | 19 + 30 | Upload (single and multiple), status, document and invoice detail, page text and images, tables, search (keyword, semantic, hybrid, filters), stats, failed jobs, corrections (PATCH re-runs validation, history kept), reprocess. **Requests without the API key are refused**; 415 for unsupported files, 413 for oversized files and requests; **upload rate limit**; `/health`, `/metrics`. |
| **Failure scenarios** | `test_review_fixes.py`, `test_pipeline.py`, `test_api.py`, `test_detect.py` | 18 + … | Corrupt, encrypted, empty and truncated files fail with a stable error code and are not retried. An LLM outage leaves a placeholder invoice flagged `EXTRACTION_FAILED` while the rest of the document survives. Queue unavailable at upload → document marked failed. Stale jobs can be reprocessed; reprocess rebuilds pages and invoices and re-links partners. |
| Search & storage | `test_search.py`, `test_storage.py`, `test_models.py` | 10 + 2 + 3 | Keyword search over invoice fields and page text, field hits highlighted; semantic search returns ranked results; hybrid de-duplicates; filters alone or with a query; **SQL injection is harmless**; vectors round-trip through pgvector; S3 put/get. |
| Evaluation harness | `test_evaluation_score.py`, `test_evaluation_system.py` | 15 + 5 | The scorer's rules (correct / wrong / missed / invented, amount and date equivalence) and the end-to-end harness's bookkeeping. |
| Config | `test_config.py` | 1 | Settings load from the environment. |

## Frontend (vitest): 77 tests in 11 files

| File | Tests | Covers |
|---|---|---|
| `uploadQueue.test.ts` | 7 | Multi-file upload queue: at most 3 concurrent, retry after a rate limit, per-file rejection kept with its message, survives navigation. |
| `proxy.test.ts` | 8 | Server-side API proxy: adds the server's API key, **ignores a client-supplied key**, rejects disallowed paths, streams uploads, 502 with a plain message when the backend is down. |
| `api.test.ts` | 5 | API client errors and query building. |
| `invoice.test.tsx` | 10 | Field editing (Enter saves, Esc cancels, a 422 keeps the typed value); line-item editing and sum check; issues ordered errors-first and linked to the related invoice; a name is asked for before the first correction. |
| `review.test.tsx`, `reviewFixes.test.tsx` | 2 + 6 | Needs-review queue; image load failures; keyboard focus in dialogs. |
| `DocumentRow.test.tsx`, `PageRail.test.tsx` | 6 + 7 | Document list states, reprocess button only for retryable failures, failed-jobs panel; a 1,000-page viewer mounts only nearby thumbnails. |
| `search.test.tsx` | 6 | Debounced search, mode switch (keyword / semantic / hybrid), highlighted snippets, filter chips, empty states. |
| `Lens.test.tsx`, `text.test.ts` | 4 + 16 | Drop zone; plain-language status, result and error sentences. |

## Browser end to end (Playwright, real stack)

| Test | Checks |
|---|---|
| upload a PDF, an image and a spreadsheet and see each result | Multi-file upload through the UI; progress; each card reports its invoices (the CSV finds 32). |
| correct a wrong total and watch the check pass | Open the review queue, see "the total says …", correct the field, enter a name, save: "All checks passed", and the correction appears in the history. |
| find an invoice by supplier name and open it | Upload, search by supplier with exact words, open the result. |
| symbols-only search explains that nothing matched | Empty-state message. |
| a password-protected PDF explains itself and offers no pointless retry | Failure reason shown in words; no retry button for a permanent failure. |
| unusual file names upload and display intact | Unicode and spaces in file names survive upload and listing. |

## How to run

```bash
docker compose up -d --build                       # LLM_MODE=replay in .env
docker compose run --rm api pytest                 # backend
cd frontend && npm ci && npm test                  # frontend unit/component
npx tsc --noEmit && npx eslint .                   # static checks
npx playwright install chromium && npm run e2e     # browser e2e (resets the demo database first)
docker compose exec api python -m scripts.record_samples   # all demo samples through the stack
```
