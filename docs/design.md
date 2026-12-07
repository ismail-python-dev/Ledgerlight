# Invoice Document Intelligence — Design

Source requirements: the AI Engineer take-home assignment. This document records the design decisions that the implementation plans build on.

## Goals

Accept PDF, JPG, PNG, TIFF, XLSX, XLS and CSV files (including ~1000-page PDFs, poor scans and corrupted files). Extract invoice fields with an LLM into JSON, using null rather than invented values. Validate the results, store and search them, expose them through a REST API and a Next.js UI, and measure accuracy on labelled data.

## Architecture

```
Next.js UI ──HTTP──> FastAPI (api) ──> Postgres + pgvector
                         │  enqueue          ▲
                         ▼                   │
                       Redis ──> Celery worker(s) ──> MinIO (files, page images)
                                     │
                                     └──> LLM (OpenRouter, OpenAI-compatible)
```

* **Single database:** PostgreSQL 16 with pgvector. Full-text search uses `tsvector` with GIN indexes; semantic search uses `vector(384)` with HNSW. There is no Mongo and no separate vector DB.
* **Queue:** Celery with a Redis broker. Large PDFs fan out to one job per page (a chord), and a finalize job then segments, extracts, validates and indexes.
* **Files:** stored in SeaweedFS (S3 API; MinIO stopped publishing free Docker images) under `documents/{sha256}/original` and `.../pages/{n}.png`. The DB stores only the key, size and sha256. Production swaps MinIO for S3 through config alone.
* **Language:** Python 3.11 for the backend (the OCR and pandas ecosystem). The spec allows alternatives to NestJS, and one language for the API and worker keeps the shared pipeline code in one place.
* **OCR:** Tesseract 5 through `pytesseract`, plus PyMuPDF for the PDF text layer and page rendering. A page uses OCR only when its text layer has fewer than 50 non-space characters. Images are pre-processed: grayscale, autocontrast, upscaled to at least 1600 px wide, and median-filtered.
* **LLM:** `nvidia/nemotron-3.5-super-vl:free` via OpenRouter, configured by `LLM_BASE_URL`, `LLM_MODEL` and `OPENROUTER_API_KEY`. JSON output is validated by Pydantic and amounts are normalized. `LLM_MODE=live|record|replay`: replay serves recorded responses from `fixtures/llm_replay/` so tests, CI and the demo run without a key.
* **Embeddings:** `fastembed` with `BAAI/bge-small-en-v1.5` (384 dims, ONNX on CPU, free, no GPU).
* **Spreadsheets:** pandas, openpyxl (xlsx) and xlrd (xls). Header synonyms map columns deterministically, and the LLM is used only when headers are not recognized. One table can hold many invoices, grouped by the invoice-number column.

## Key decisions

1. **Invoice segmentation in long PDFs** is heuristic, not one LLM call per page: a page starts a new invoice when it contains an invoice-number label whose value differs from the current invoice's, or a "Page 1 of N" marker. This holds 1000-page PDFs to roughly one LLM call per invoice.
2. **Anti-hallucination:** after extraction, the normalized `invoice_number`, `supplier_name` and `customer_name` must appear in the source text. Otherwise they are set to null and the field confidence drops to 0. The prompt also instructs the model to use null when a value is absent.
3. **Duplicates and cross-verification:** an identical file (same sha256) is idempotent, and the upload returns the existing document. The same `(normalized supplier, invoice_number)` in another document gives one of two results. If total, date and currency all match, it is `DUPLICATE_INVOICE` (warning). If any differ, it is `CROSS_DOC_MISMATCH` (error, listing the fields). This covers the scenario's PDF↔PDF and PDF↔Excel cross-verification.
4. **Manual review:** an invoice needs review if it has any error-severity issue, or any field confidence below 0.6.
5. **Corrections** are append-only rows in `corrections` (field, old, new, user, timestamp). Applying one re-runs validation.

## Data model

`documents`(id, filename, file_type, sha256 unique, size_bytes, storage_key, page_count, status[queued|processing|completed|needs_review|failed], error, created_at, updated_at)
`pages`(id, document_id, page_no, text, method[text|ocr|sheet], ocr_confidence, image_key, tsv tsvector GENERATED)
`invoices`(id, document_id, page_start, page_end, sheet_name, invoice_number, invoice_date, supplier_name, customer_name, subtotal numeric(18,2), tax, total, currency char(3), raw_extraction jsonb, field_confidence jsonb, needs_review bool, status, created_at, updated_at; index (lower(supplier_name), invoice_number))
`line_items`(id, invoice_id, position, description, quantity numeric, unit_price numeric, amount numeric)
`validation_errors`(id, invoice_id, code, field, severity, message, created_at)
`corrections`(id, invoice_id, field, old_value, new_value, corrected_by, created_at)
`processing_jobs`(id, document_id, stage[ingest|page|extract|finalize], page_no, status[queued|running|succeeded|failed|dead], attempts, error, started_at, finished_at)
`chunks`(id, document_id, invoice_id null, page_no, content, embedding vector(384) HNSW cosine)

## Delivery

`git clone` → `cp .env.example .env` → `docker compose up --build` → UI at http://localhost:3000, API docs at http://localhost:8000/docs. Containers: postgres (pgvector), redis, minio, api, worker, frontend. Migrations run on api start. Security: an `X-API-Key` header on every `/api` route, upload limits (200 MB, 2000 pages, magic-byte type check), per-key rate limiting, non-root containers, and parameterized SQL only. Ops: `/health`, `/metrics` (Prometheus), JSON logs, retries with exponential backoff (3 attempts) followed by a `dead` status and reprocess, `make backup` (pg_dump), and GitHub Actions CI. No live hosting: docker-compose plus a recorded walkthrough.

## Work split (one plan each)

1. **Backend core:** ingestion, extraction, validation, DB, search, worker and API, fully tested. *(Plan 1)*
2. **Data and evaluation:** synthetic generator (all formats, degraded scans, 1000-page PDF, corrupted, duplicates, PDF↔Excel pairs), `samples/`, the DocILE download script, and an evaluation harness and report.
3. **Frontend:** Next.js upload, progress, invoice detail and correction, validation errors, and search.
4. **Delivery:** README, architecture diagram, CI, backup, and walkthrough.
