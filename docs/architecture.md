# Architecture

The system has six containers, all started by `docker compose up`. Everything is free and open source, and the only external call is the LLM, which is optional (see [LLM modes](#llm-modes)).

## System diagram

```mermaid
flowchart LR
    user([User / browser])
    client([API client])

    subgraph compose[docker compose]
        fe["<b>frontend</b><br/>Next.js 16 · React 19<br/>:3000"]
        api["<b>api</b><br/>FastAPI · Uvicorn<br/>:8000<br/>auth · rate limit · /metrics"]
        redis[("<b>redis</b><br/>Celery broker + results<br/>rate-limit counters")]
        worker["<b>worker</b><br/>Celery<br/>PyMuPDF · Tesseract OCR<br/>pandas/openpyxl/xlrd<br/>validation · fastembed"]
        pg[("<b>postgres</b><br/>PostgreSQL 16 + pgvector<br/>metadata · text · results<br/>tsvector + HNSW indexes")]
        s3[("<b>s3</b><br/>SeaweedFS, S3 API<br/>original files<br/>page images")]
    end

    llm{{"LLM<br/>OpenRouter, OpenAI-compatible<br/>nemotron-3.5-super-vl:free"}}

    user -->|HTTPS| fe
    fe -->|"/api/proxy/* + X-API-Key<br/>(key stays server-side)"| api
    client -->|"REST + X-API-Key"| api
    api -->|enqueue| redis
    redis -->|tasks| worker
    api <-->|SQL| pg
    api -->|put / get files| s3
    worker <-->|SQL| pg
    worker <-->|files, page images| s3
    worker -.->|"extraction prompt<br/>(live / record mode)"| llm
```

## What happens to an uploaded file

```mermaid
flowchart TD
    up["POST /api/documents<br/>(multipart, one or many files)"] --> chk{"type allowed?<br/>extension + magic bytes<br/>size ≤ 200 MB"}
    chk -- no --> r415["415 / 413: rejected,<br/>nothing stored"]
    chk -- yes --> dup{"same sha256<br/>already stored?"}
    dup -- yes --> same["return the existing document<br/>(idempotent)"]
    dup -- no --> store["store original in S3<br/>insert documents row (queued)<br/>202 Accepted"]
    store --> pd["<b>process_document</b><br/>open file, count pages/sheets<br/>corrupt or encrypted → failed"]
    pd --> pages["<b>ingest_page × N</b> (parallel chord)<br/>PDF text layer, or render + OCR when a page has &lt; 50 chars<br/>images: preprocess + Tesseract<br/>sheets: one 'page' per sheet"]
    pages --> plan["<b>plan_extraction</b><br/>PDF/image: split pages into invoices (heuristic splitter)<br/>sheet: map columns, group rows by invoice number"]
    plan --> ext["<b>extract_segment × M</b> (parallel chord)<br/>known sheet columns → no LLM<br/>otherwise LLM → JSON → Pydantic → normalise<br/>values not found in the source text → null"]
    ext --> link["<b>link</b><br/>validation rules per invoice<br/>duplicate / cross-document checks<br/>needs_review flag → document status"]
    link --> idx["<b>index</b><br/>chunk page text + invoice summary<br/>fastembed (bge-small, 384-d) → pgvector"]
    idx --> done(["completed / needs_review"])
```

Every stage is a separate Celery task and writes a `processing_jobs` row (stage, attempts, error, timings). This is the processing history the UI shows, and it is how the evaluation measures time per stage.

## Design decisions

| Decision | Why |
|---|---|
| **One Python backend** (FastAPI API and Celery worker share `app/`) | OCR, PDF and spreadsheet libraries are Python. One codebase means the API and worker can never disagree on the pipeline. The brief allows alternatives to NestJS. |
| **Celery + Redis, a chord per document** | OCR and LLM calls are slow, so uploads return `202` at once. Pages of a 1,000-page PDF are processed in parallel and then joined. Workers scale horizontally (`docker compose up --scale worker=4`). |
| **PostgreSQL + pgvector instead of a separate vector DB** | One database holds metadata, text, results, history and embeddings. Keyword search (`tsvector`, GIN) and semantic search (HNSW, cosine) can be combined in one query with the same invoice-level filters, and there is one thing to back up. |
| **S3 API (SeaweedFS locally)** | Files stay out of the database. Production points `S3_ENDPOINT` at any S3 service, with no code change. MinIO no longer publishes free images, so SeaweedFS is used locally. |
| **OCR only where needed** | A PDF page is OCR'd only when its text layer has fewer than 50 characters. A digital 1,000-page PDF reads in seconds per hundred pages; scans cost about 2 s a page. |
| **Heuristic invoice splitter, not one LLM call per page** | A 1,000-page PDF costs about one LLM call per *invoice*, not per page. It splits 89.5% of the 749 invoices in the held-out 1,000-page test PDF exactly right (see the [evaluation report](../reports/evaluation.md)). |
| **Spreadsheets mapped without the LLM** | Header synonyms map columns deterministically, and rows are grouped by invoice number. This is fast, free and 100% accurate on the labelled sheets. The LLM is used only if the headers are not recognised. |
| **No invented values** | The prompt asks for `null` when a value is absent. After extraction, the invoice number, supplier and customer must actually appear in the source text, or they are set to `null` with confidence 0. Measured: no invented values on the labelled set (see the report). |
| **Validation as separate rules** | Rules are plain functions with stable codes (`TOTAL_MISMATCH`, `DUPLICATE_INVOICE`, ...) and a severity. Any error, or a field confidence below 0.6, sets `needs_review`. A correction re-runs the rules. |
| **Append-only corrections** | Every manual edit is a `corrections` row (field, old, new, who, when), so the history of a value is never lost. |
| **Record / replay of LLM answers** | The free LLM quota is about 50 calls a day. Recorded answers let tests, the demo and evaluation reruns work offline and give the same result every time. |

## LLM modes

`LLM_MODE` in `.env`:

| mode | behaviour |
|---|---|
| `live` | Calls the LLM for every extraction. Production setting. |
| `record` | Calls the LLM and saves each answer under `fixtures/…/<sha256 of model + prompt>.json`, reusing saved answers. |
| `replay` | Never calls the network: serves saved answers only (default in `.env.example`). The 23 files in `samples/` work with no API key. A file with no recording fails extraction with a clear message; spreadsheets with known headers need no LLM at all. |

## Security

* **API key.** Every `/api/*` route needs the `X-API-Key` header. The web app calls the API through its own server-side proxy (`/api/proxy/*`), so the key is never sent to the browser.
* **Rate limit.** 120 requests per minute per key (slowapi, counters in Redis).
* **Upload limits.** 200 MB per file, 500 MB per request, 2,000 pages. The type must match both the extension and the magic bytes: a renamed `.exe` or a `.docx` is refused.
* **Database access.** All SQL goes through SQLAlchemy with bound parameters.
* **Containers.** They run as non-root users. Secrets come only from `.env`, which is git-ignored.
* **Health and metrics.** `/health` serves container healthchecks. `/metrics` serves Prometheus metrics.

## Reliability

* **Retries.** Transient errors (LLM, database, S3, timeouts) are retried with exponential backoff, 3 times. After that the job is marked `dead` and the document `failed`. `POST /api/documents/{id}/reprocess` starts it again.
* **Corrupt files.** They fail immediately with a stable error code and are never retried.
* **Isolated extraction failures.** If one invoice in a long PDF fails extraction, only that invoice is flagged (`EXTRACTION_FAILED`). The rest of the document survives.
* **Time limits.** Each task has soft and hard time limits, well inside the broker's visibility timeout, so a task is never run twice by accident.
* **Backups.** `make backup` writes a `pg_dump` to `backups/`.
