# Test results

Run on 2026-12-07 on a Windows 11 laptop (no graphics card) with Docker Desktop.

| Tests | Tool | Result |
|---|---|---|
| Backend | pytest | **248 passed, 0 failed** |
| Frontend | vitest | **77 passed, 0 failed** |
| Browser tests on the running system | Playwright | **6 passed, 0 failed** |
| Code checks | TypeScript and ESLint | no problems |
| All 24 sample files through the running system | `scripts.record_samples` | **24 files, 0 problems** |

Accuracy and speed are in the [evaluation report](evaluation.md). This page is about the automated tests.

## How the tests run

* **No internet and no API key.** AI answers come from saved real answers, so the tests are fast and give the same result every time.
* **Real database, storage and OCR.** The backend tests run inside the container against real PostgreSQL, real file storage and real Tesseract, in a separate test database.
* **Test files are made by the tests themselves:** PDFs, scans, pictures, spreadsheets and broken files.

## Backend tests, by what the assignment asks

| Area | Test files | What is checked |
|---|---|---|
| Document processing | `test_detect.py`, `test_ingest_pdf.py`, `test_pipeline.py`, `test_segment.py` | File type checks, reading PDFs, the full path from upload to saved invoice, splitting PDFs with many invoices |
| OCR | `test_ingest_image.py`, `test_ingest_pdf.py` | Reading PNG, JPG and TIFF pictures and scanned PDF pages |
| Spreadsheet parsing | `test_ingest_sheet.py`, `test_sheet_mapper.py` | XLSX, XLS and CSV, several sheets, different layouts and number formats |
| AI extraction | `test_llm.py`, `test_schema.py` | Saved-answer mode, retries, checking the AI's JSON, and that a value not in the file becomes empty |
| Validation | `test_rules.py`, `test_cross.py` | Missing fields, sums that do not add up, future dates, duplicates and mismatched copies |
| API endpoints | `test_api.py`, `test_frontend_api.py`, `test_search.py` | Upload, status, results, search, corrections, reprocess, and refusal without the API key |
| Failure scenarios | `test_review_fixes.py`, `test_pipeline.py`, `test_api.py` | Broken, locked and empty files; the AI being unavailable; the queue being down |

## Frontend tests

77 tests covering the upload queue, the server-side API proxy, editing and correcting invoice fields, the review list, the document list and search.

## Browser tests

| Test | What it checks |
|---|---|
| Upload a PDF, a picture and a spreadsheet | Each file is processed and shows its result |
| Correct a wrong total | The check passes after the fix, and the change shows in the history |
| Search by supplier name | The invoice is found and opens |
| Search with only symbols | A clear "nothing matched" message |
| Upload a password-locked PDF | The reason is shown, and no retry button is offered |
| Upload files with unusual names | The names are shown correctly |

## How to run

```bash
docker compose up -d --build
docker compose run --rm api pytest                 # backend
cd frontend && npm ci && npm test                  # frontend
npx tsc --noEmit && npx eslint .                   # code checks
npx playwright install chromium && npm run e2e     # browser tests (empties the demo database first)
```
