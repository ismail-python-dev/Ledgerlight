# Database schema

The database is PostgreSQL with the `pgvector` add-on. The tables are created automatically when the `api` container starts. The code for them is in `backend/app/models.py`.

## Diagram

```mermaid
erDiagram
    documents ||--o{ pages : "has"
    documents ||--o{ invoices : "contains"
    documents ||--o{ processing_jobs : "history"
    documents ||--o{ chunks : "search text"
    invoices ||--o{ line_items : "has"
    invoices ||--o{ validation_errors : "problems"
    invoices ||--o{ corrections : "changes"

    documents {
        bigint id PK
        varchar filename
        varchar file_type
        varchar sha256 "fingerprint of the file"
        varchar storage_key "where the file is stored"
        int page_count
        varchar status
        text error
    }
    pages {
        bigint id PK
        bigint document_id FK
        int page_no
        text text
        varchar method "text, ocr or sheet"
        float ocr_confidence
    }
    invoices {
        bigint id PK
        bigint document_id FK
        int page_start
        int page_end
        varchar invoice_number
        date invoice_date
        varchar supplier_name
        varchar customer_name
        numeric subtotal
        numeric tax
        numeric total
        char currency
        jsonb raw_extraction "the AI answer as returned"
        jsonb field_confidence
        bool needs_review
    }
    line_items {
        bigint id PK
        bigint invoice_id FK
        text description
        numeric quantity
        numeric unit_price
        numeric amount
    }
    validation_errors {
        bigint id PK
        bigint invoice_id FK
        varchar code
        varchar field
        varchar severity "error or warning"
        text message
        bigint related_invoice_id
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
        varchar stage
        varchar status
        int attempts
        text error
        timestamptz started_at
        timestamptz finished_at
    }
    chunks {
        bigint id PK
        bigint document_id FK
        bigint invoice_id FK
        text content
        vector embedding
    }
```

## Tables

| Table | What it stores |
|---|---|
| `documents` | One row per uploaded file: name, type, size, status. The file itself is in file storage, not here. |
| `pages` | The text read from each page or sheet, and how it was read. |
| `invoices` | One row per invoice found, with the extracted fields. One file can hold many invoices. |
| `line_items` | The item rows of each invoice. |
| `validation_errors` | Each problem the checks found. For a duplicate or mismatch, it points to the other invoice. |
| `corrections` | Every manual change: old value, new value, who and when. Rows are only added, never changed. |
| `processing_jobs` | The history of each processing step, with attempts, errors and times. |
| `chunks` | Pieces of text with their number form (embedding), used for search by meaning. |

Deleting a document also deletes everything that belongs to it.

## Search

* **Keyword search** uses PostgreSQL's built-in text search on page text and on invoice number, supplier and customer.
* **Search by meaning** turns the question into numbers and finds the closest text pieces in `chunks`.
* **Hybrid** (the default) joins both result lists.

Filters work in every mode: supplier, currency, status, needs review, date range and amount range. Indexes exist for these filters and for the duplicate check.
