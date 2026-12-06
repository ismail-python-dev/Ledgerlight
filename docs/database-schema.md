# Database schema

PostgreSQL 16 with the `pgvector` extension. The schema is created by Alembic migrations (`backend/migrations/versions/`), which run automatically when the `api` container starts. The ORM models are in `backend/app/models.py`.

## Entity-relationship diagram

```mermaid
erDiagram
    documents ||--o{ pages : "has"
    documents ||--o{ invoices : "contains"
    documents ||--o{ processing_jobs : "history"
    documents ||--o{ chunks : "indexed as"
    invoices ||--o{ line_items : "has"
    invoices ||--o{ validation_errors : "flagged with"
    invoices ||--o{ corrections : "edited by"
    invoices |o--o{ chunks : "summary"
    invoices |o--o{ validation_errors : "related_invoice_id"

    documents {
        bigint id PK
        varchar filename
        varchar file_type "pdf|png|jpg|tiff|xlsx|xls|csv"
        varchar sha256 UK "content hash: idempotent upload"
        bigint size_bytes
        varchar storage_key "S3 key of the original"
        int page_count
        varchar status "queued|processing|completed|needs_review|failed"
        text error
        varchar error_code "stable code for the UI"
        timestamptz created_at
        timestamptz updated_at
    }
    pages {
        bigint id PK
        bigint document_id FK
        int page_no "unique per document"
        text text "extracted text"
        varchar method "text|ocr|sheet"
        float ocr_confidence
        varchar image_key "rendered page image in S3"
        tsvector tsv "generated, GIN"
    }
    invoices {
        bigint id PK
        bigint document_id FK
        int page_start
        int page_end
        varchar sheet_name
        varchar invoice_number
        date invoice_date
        varchar supplier_name
        varchar customer_name
        numeric subtotal "18,2"
        numeric tax "18,2"
        numeric total "18,2"
        char currency "ISO 4217"
        jsonb raw_extraction "LLM / mapper output as returned"
        jsonb field_confidence "per field 0..1"
        bool needs_review
        tsvector search_tsv "generated, GIN"
        timestamptz created_at
        timestamptz updated_at
    }
    line_items {
        bigint id PK
        bigint invoice_id FK
        int position
        text description
        numeric quantity "18,4"
        numeric unit_price "18,4"
        numeric amount "18,2"
    }
    validation_errors {
        bigint id PK
        bigint invoice_id FK
        varchar code "TOTAL_MISMATCH, ..."
        varchar field
        varchar severity "error|warning"
        text message
        bigint related_invoice_id "duplicate / mismatch counterpart"
        timestamptz created_at
    }
    corrections {
        bigint id PK
        bigint invoice_id FK
        varchar field
        text old_value
        text new_value
        varchar corrected_by
        timestamptz created_at
    }
    processing_jobs {
        bigint id PK
        bigint document_id FK
        varchar stage "ingest|page|extract|finalize|index"
        int page_no
        varchar status "queued|running|succeeded|failed|dead"
        int attempts
        text error
        timestamptz started_at
        timestamptz finished_at
    }
    chunks {
        bigint id PK
        bigint document_id FK
        bigint invoice_id FK "null for page chunks"
        int page_no
        varchar kind "page|summary"
        text content
        vector embedding "384-d, HNSW cosine"
    }
```

Every foreign key is `ON DELETE CASCADE`: deleting a document removes everything derived from it.

## Tables

| Table | What it stores (brief requirement) | Notes |
|---|---|---|
| `documents` | **Document metadata**: one row per uploaded file. | `sha256` is unique, so uploading the same bytes again returns the existing document. The original file is kept in object storage (`storage_key`), not in the database. |
| `pages` | **Extracted text**: one row per PDF page, image frame or spreadsheet sheet. | `method` records how the text was obtained, and `ocr_confidence` is the mean Tesseract confidence. `tsv` is a generated full-text column. |
| `invoices` | **Structured results**: one row per invoice found. A PDF may hold many, and a spreadsheet may hold hundreds. | Amounts are `numeric`, never float. `raw_extraction` keeps the model's answer before normalisation for audit, and `field_confidence` drives the review flag. |
| `line_items` | Line items of an invoice, in order. | |
| `validation_errors` | **Validation errors**: one row per issue found by the rules. | `severity=error` sets `needs_review`. `related_invoice_id` points at the other invoice of a duplicate or cross-document mismatch. |
| `corrections` | **Manual corrections**: append-only audit trail. | Rows are never updated or deleted. The invoice row holds the current value, and this table holds how it got there. |
| `processing_jobs` | **Processing history**: one row per pipeline stage (and per page for page jobs). | Attempts, errors and timings. A `dead` job is what reprocessing restarts. |
| `chunks` | **Semantic search** index. | Text chunks of about 1,000 characters (150 overlap) per page, plus one `summary` chunk per invoice. Embedded with `BAAI/bge-small-en-v1.5`. |

## Indexes

| Index | Used by |
|---|---|
| `documents.sha256` (unique) | Idempotent upload / exact-duplicate detection. |
| `documents.status` | Status filters, dashboard counts. |
| `pages (document_id, page_no)` unique | Page lookup, at most one row per page. |
| `pages.tsv` GIN | Keyword search over document text. |
| `invoices.search_tsv` GIN | Keyword search over invoice number, supplier and customer. |
| `invoices (lower(trim(supplier_name)), upper(invoice_number))` | Duplicate and cross-document check (same supplier and number). |
| `invoices (regexp_replace(upper(invoice_number), '[^A-Z0-9]', '', 'g'))` | The same check when only the number matches but its punctuation differs (`INV-001` vs `INV001`). |
| `invoices.invoice_date`, `.total`, `.currency`, `.needs_review`, `.document_id` | Search filters (date range, amount range, currency, review queue). |
| `chunks.embedding` HNSW (`vector_cosine_ops`) | Semantic search, nearest neighbours by cosine distance. |
| `chunks (invoice_id, kind)` | Replacing an invoice's summary chunk after a correction. |
| `validation_errors.code`, `.invoice_id`; `corrections.invoice_id`; `line_items.invoice_id`; `processing_jobs.document_id`, `.status` | Joins and the failed-jobs view. |

## Search

`GET /api/search?q=…&mode=keyword|semantic|hybrid` (`backend/app/search/query.py`):

* **keyword:** `websearch_to_tsquery` against `pages.tsv` and `invoices.search_tsv`, ranked with `ts_rank_cd`.
* **semantic:** the query is embedded with the same model and the nearest `chunks` are found by cosine distance.
* **hybrid (default):** both lists are merged with Reciprocal Rank Fusion (k = 60).

Filters work in every mode and are invoice-level: supplier, currency, status, needs_review, date range, total range. All SQL is parameterised.
