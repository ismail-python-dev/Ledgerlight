# Ledgerlight: AI document intelligence for invoices

Upload invoices as PDF, JPG, PNG, TIFF, XLSX, XLS or CSV, including scans, poor photos, 1,000-page PDFs and broken files. Ledgerlight reads them, extracts the invoice fields with an LLM, checks the numbers, flags what needs a person, and makes everything searchable through a REST API and a web app.

Built for an AI Engineer take-home assignment. Everything runs locally with `docker compose` on free, open-source components. The only external service is a free LLM, and it is optional (see [LLM modes](#llm-modes)).

| | |
|---|---|
| Architecture & design decisions | [docs/architecture.md](docs/architecture.md) |
| Database schema | [docs/database-schema.md](docs/database-schema.md) |
| Evaluation report (measured metrics) | [reports/evaluation.md](reports/evaluation.md) · full tables: [reports/evaluation/metrics.md](reports/evaluation/metrics.md) |
| Test results | [reports/test-results.md](reports/test-results.md) |
| Dataset generator | [datagen/README.md](datagen/README.md) |

## Quick start

Requirements: Docker Desktop (or Docker Engine + Compose v2), about 6 GB of free disk and 8 GB of RAM. No GPU is needed.

```bash
git clone https://github.com/ismail-python-dev/Ledgerlight.git && cd Ledgerlight
cp .env.example .env          # defaults work as-is: LLM_MODE=replay needs no API key
docker compose up -d --build  # first build ~5-10 min (Tesseract, Python and Node dependencies)
```

| | URL |
|---|---|
| Web app | http://localhost:3000 |
| API docs (Swagger) | http://localhost:8000/docs (click **Authorize** and enter the `API_KEY` from `.env`) |
| Health / Prometheus metrics | http://localhost:8000/health · http://localhost:8000/metrics |

Database migrations run automatically when the `api` container starts. `docker compose ps` should show six healthy containers: `postgres`, `redis`, `s3`, `api`, `worker`, `frontend`.

### Try it

Open http://localhost:3000 and drag in the files from [`samples/`](samples/). They are 24 fully synthetic files covering every format and every validation case, and their LLM answers are recorded, so they process without an API key:

| Files | What they show |
|---|---|
| `synth_pdf_0001-0003.pdf` | Digital PDF → fields and line items. |
| `synth_scan_0001.pdf`, `image_sample.png/.jpg/.tiff` | OCR on a scanned PDF and on images (multi-page TIFF). |
| `synth_csv_*.csv`, `synth_xlsx_*.xlsx`, `synth_xls_0001.xls` | Spreadsheets: one invoice per row, one line item per row, European number format, messy layout, legacy XLS, multiple sheets. |
| `synth_long_0001.pdf` | One invoice over 3 pages with 70 line items. |
| `synth_bundle_0001.pdf` | One PDF holding 8 invoices, split automatically. |
| `synth_pdf_0033/0039/0057/0051.pdf` | Planted problems: total mismatch, line items that don't add up, missing invoice number, no tax line. |
| `cross_pdf_pdf_0002_b.pdf`, `cross_pdf_pdf_0003_b.pdf` | PDF↔PDF cross-verification: the same invoice again (duplicate), and the same invoice with a changed total (mismatch). |
| `cross_pdf_excel_0001_b.xlsx` (with `synth_pdf_0001.pdf`) | PDF↔Excel cross-verification: the spreadsheet export of that PDF invoice, with the total changed. |
| `corrupt_0002.pdf`, `corrupt_0006.pdf`, `corrupt_0010.xlsx` | Truncated, encrypted and broken files fail cleanly with a reason. |

Then:
* open a document to see the extracted fields next to the source page;
* fix a value in **Needs review** (the history is kept);
* reprocess a failed document;
* search with keywords and filters, or in plain language ("advertising airtime").

To start again from an empty database:

```bash
docker compose exec api python -m scripts.reset_demo --yes
```

### Using the live LLM

To process your own documents, get a free key at https://openrouter.ai/settings/keys and set it in `.env`:

```
OPENROUTER_API_KEY=sk-or-v1-...
LLM_MODE=live
```

Then run `docker compose up -d api worker`. The default model is `nvidia/nemotron-3.5-super-vl:free`. Any OpenAI-compatible endpoint and model can be used through `LLM_BASE_URL` and `LLM_MODEL`.

## How it works

```
Browser ──> Next.js (frontend) ──proxy + API key──> FastAPI (api) ──> PostgreSQL + pgvector
                                                        │ enqueue           ▲
                                                        ▼                   │
                                                      Redis ──> Celery worker(s) ──> S3 (SeaweedFS)
                                                                    │
                                                                    └──> LLM (OpenRouter)
```

1. **Upload** (`POST /api/documents`). The file type is checked against both its extension and its content, and size and page limits are applied. The original is stored in S3, and the API answers `202` immediately. Identical bytes return the existing document.
2. **Ingest**, one Celery job per page, in parallel:
   * PDF pages use their text layer, or are rendered and OCR'd with Tesseract when they have no text;
   * images are cleaned up (grayscale, contrast, upscale, denoise) and then OCR'd;
   * spreadsheets are read with pandas, openpyxl and xlrd, sheet by sheet.
3. **Split**. A long PDF is cut into one page range per invoice by a heuristic: page-number markers, invoice numbers, shared reference numbers and shared vocabulary. This means one LLM call per invoice, not per page.
4. **Extract**.
   * **Spreadsheets** with recognisable headers are mapped column by column, with no LLM.
   * **Everything else** goes to the LLM, which returns JSON. The JSON is checked against a schema and normalised: amounts, dates in several locales, and ISO currency codes.
   * **Missing values stay `null`.** The model is told to return `null` rather than guess. An invoice number, supplier or customer that does not appear in the source text is discarded.
5. **Validate**. Rules raise stable codes, and any error or low-confidence field sends the invoice to review:
   * missing fields, negative or zero amounts, future dates, tax larger than subtotal;
   * subtotal + tax ≠ total, line items ≠ subtotal, quantity × price ≠ amount;
   * duplicate invoices, and cross-document mismatches (same supplier and number, different total, date or currency, PDF↔PDF or PDF↔Excel).
6. **Index**. Page text is indexed for Postgres full-text search, and text chunks plus an invoice summary are embedded locally (`bge-small-en`, 384 dimensions) into pgvector for semantic search.

Every stage is recorded in `processing_jobs` (attempts, errors, timings). Transient failures retry with backoff. A document that still fails is marked `failed` and can be reprocessed. Design decisions and their reasons are in [docs/architecture.md](docs/architecture.md).

## REST API

All `/api` routes require the header `X-API-Key: <API_KEY>`. The full OpenAPI schema is at `/docs`.

| Method & path | Purpose |
|---|---|
| `POST /api/documents` | Upload one or more files (multipart `files`). Returns `202` with a document id per file. |
| `GET /api/documents` | List documents (filter by status, paginated). |
| `GET /api/documents/{id}` | Document detail: pages, invoices, processing history. |
| `GET /api/documents/{id}/status` | Processing status and per-stage progress. |
| `GET /api/documents/{id}/file` · `/pages/{n}` · `/pages/{n}/image` · `/tables` | The original file, a page's text, a page image, spreadsheet tables. |
| `POST /api/documents/{id}/reprocess` | Re-run a failed or stuck document. |
| `GET /api/invoices/{id}` | Extracted invoice: fields, line items, confidences, validation errors, correction history. |
| `PATCH /api/invoices/{id}` | Manual correction of fields and/or line items. Validation re-runs, and every change is logged. |
| `GET /api/search` | `q`, `mode=keyword\|semantic\|hybrid`, filters `supplier`, `currency`, `status`, `needs_review`, `date_from/to`, `min/max_total`, `sort`, `limit/offset`. |
| `GET /api/stats` · `GET /api/jobs` | Counts for the UI; failed and dead jobs. |

Example:

```bash
KEY=change-me-dev-key
curl -s -H "X-API-Key: $KEY" -F files=@samples/synth_pdf_0001.pdf http://localhost:8000/api/documents
curl -s -H "X-API-Key: $KEY" "http://localhost:8000/api/search?q=consulting&mode=hybrid&needs_review=true"
```

## Configuration

All settings come from `.env` (see [.env.example](.env.example)):

| Variable | Default | Meaning |
|---|---|---|
| `OPENROUTER_API_KEY` | – | LLM key (only for `live` / `record`). |
| `LLM_MODE` | `replay` | `live`, `record` or `replay` (see below). |
| `LLM_BASE_URL`, `LLM_MODEL` | OpenRouter, Nemotron 3.5 Super VL (free) | Any OpenAI-compatible endpoint. |
| `API_KEY` | `change-me-dev-key` | Required on every API call. **Change it.** |
| `S3_ACCESS_KEY`, `S3_SECRET_KEY`, `S3_BUCKET` | dev values | Object storage (SeaweedFS, S3-compatible). |
| `MAX_UPLOAD_MB`, `MAX_PAGES` | 200, 2000 | Upload limits. |
| `REVIEW_CONFIDENCE` | 0.6 | Fields below this confidence send an invoice to review. |
| `OCR_TEXT_MIN_CHARS` | 50 | PDF pages with less text than this are OCR'd. |

### LLM modes

| Mode | Behaviour |
|---|---|
| `live` | Call the LLM for every extraction. Production. |
| `record` | Call the LLM and save each answer, keyed by a hash of model + prompt. |
| `replay` | Never call the network: use saved answers only. Used by the tests, the demo and evaluation reruns. A document with no saved answer fails extraction with a clear message, while spreadsheets with known headers need no LLM at all. |

The free model allows about 50 calls a day. Record and replay are what make the test suite, the demo and the evaluation repeatable within that limit.

## Tests

```bash
docker compose run --rm api pytest                 # backend: 248 tests, own database (invoices_test)
cd frontend && npm ci && npm test                  # frontend unit/component tests (vitest)
cd frontend && npx playwright install chromium && npm run e2e   # browser end-to-end, against the running stack
```

The tests cover document processing, OCR, spreadsheet parsing, AI extraction (replayed answers), validation, the API endpoints and the failure scenarios. Results: [reports/test-results.md](reports/test-results.md).

## Evaluation

The system was measured on **1,012 labelled files** (2,280 invoices):
* 500 real documents from [DocILE](https://github.com/rossumai/docile), with their human labels;
* derived versions of them: images, degraded scans, a 1,000-page PDF and spreadsheets;
* synthetic invoices with planted problems;
* corrupted files.

Headline results (method and error analysis in **[reports/evaluation.md](reports/evaluation.md)**):

| | Result |
|---|---|
| Files handled as expected (processed, or broken files refused or failed cleanly) | 1,012 / 1,012 |
| Good files failing end to end | 0 / 70 |
| Spreadsheet extraction (518 invoices, no LLM) | 100% field accuracy |
| Synthetic PDF extraction (LLM) | 100% |
| Real DocILE PDFs and scans/photos (LLM, every quality level) | 61.5% strict, 67.6% counting values the labels omit. OCR on degraded images is the main limit. |
| Invented values | No invoice number, supplier or customer outside the source text. 19 of the 20 values returned where the label was empty are printed on the page. |
| Validation: planted problems caught | 39 / 39 (rules), 11 / 12 end to end; 0 false errors on 62 clean invoices |
| 1,000-page, 749-invoice PDF split into invoices | 89.5% exact page ranges |
| Time | about 0.01 s/page for digital PDFs, about 2 s/page for OCR; a median of 28 s per document end to end with the free LLM |

DocILE content is used under its research licence and is never committed. Rebuild the dataset with the [generator](datagen/README.md), then rerun:

```bash
docker compose -f docker-compose.yml -f docker-compose.eval.yml up -d
docker compose exec api python -m evaluation components         # tier 2: all 1,012 files, no LLM
docker compose exec api python -m evaluation system --reset      # tier 1: 90 files end to end with the LLM
docker compose exec api python -m evaluation report              # writes reports/evaluation/metrics.md
```

## Operations

* **Scale.** Add more workers with `docker compose up -d --scale worker=4`. Pages and invoices of one document are processed in parallel.
* **Logs.** `docker compose logs -f api worker`.
* **Backup.** `make backup` writes a `pg_dump` to `backups/`.
* **Security.** API key on every route, and the key never reaches the browser. Rate limiting is 120 requests per minute per key. Uploads are checked by type and magic bytes, with size and page limits. SQL is parameterised, containers run as non-root, and secrets live only in `.env` (git-ignored).

## Project layout

```
backend/
  app/
    api/         FastAPI routes, schemas, auth and rate limiting
    ingest/      file type detection, PDF text/OCR, image OCR, spreadsheet reading
    extract/     LLM client (live/record/replay), prompt, schema, invoice splitter, sheet column mapper
    validate/    validation rules and the duplicate / cross-document check
    search/      chunking, embeddings, keyword/semantic/hybrid search
    pipeline.py  the processing stages; tasks.py runs them as Celery jobs
  migrations/    Alembic
  evaluation/    evaluation harness (tier 1 end to end, tier 2 components, report)
  tests/         pytest suite
  fixtures/llm_replay/   recorded LLM answers for samples/ and tests
frontend/        Next.js app (upload, documents, review and correction, search), vitest and Playwright tests
datagen/         labelled dataset generator (DocILE-derived, synthetic, corrupted)
samples/         24 synthetic demo files + labels.json
docs/            architecture, database schema, design notes
reports/         evaluation report, metrics and test results
```

## Limitations

* **Degraded images.** OCR quality on heavily degraded images is the main accuracy limit. It is measured in the [evaluation report](reports/evaluation.md).
* **Free LLM quota.** About 50 calls a day, so a large backlog needs a paid key or a self-hosted model. Changing the model takes only `LLM_BASE_URL` and `LLM_MODEL`.
* **Single API key.** Authentication is one shared key per deployment, with no user accounts. Corrections record a free-text "corrected by" name.
