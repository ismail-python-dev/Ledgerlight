# Design notes

The main choices in this project and the reason for each. The diagram is in [architecture.md](architecture.md) and the tables are in [database-schema.md](database-schema.md).

## Choices

| Choice | Reason |
|---|---|
| **Python for the backend** (FastAPI for the API, Celery for the worker) | The OCR and spreadsheet tools are Python tools. One language for the API and the worker lets both share the same code. |
| **One database: PostgreSQL with pgvector** | It does keyword search and search by meaning in one place, so no second database is needed. |
| **Redis as the job queue** | OCR and AI calls are slow. The API answers at once and the worker does the slow work in the background. |
| **Files kept outside the database** (SeaweedFS, S3-compatible, runs locally) | Large files slow a database down. The database stores only the file's address, size and fingerprint. |
| **Tesseract for OCR, PyMuPDF for PDFs** | Free and run on a normal CPU. A PDF page is sent to OCR only when it has almost no text of its own. |
| **A free AI model through OpenRouter** | No cost. Any OpenAI-compatible model can be used by changing two settings. |
| **Local embedding model** (`bge-small-en`) | Search by meaning works without any outside service. |
| **Spreadsheets read without the AI** | Column headers are matched to fields directly. This is exact, fast and uses no AI calls. |

## Rules the system follows

1. **One AI call per invoice, not per page.** A long PDF is first cut into invoices using page markers, invoice numbers and shared words. This keeps a 1,000-page PDF affordable.
2. **No invented values.** The AI is told to return empty when a value is not there. An invoice number, supplier or customer that does not appear in the file's text is thrown away.
3. **Same file twice.** Uploading the exact same file again returns the existing record.
4. **Same invoice in two files.** If the invoice number and supplier match and the total, date and currency agree, it is marked as a duplicate. If any of them differ, it is marked as a mismatch. This covers PDF-to-PDF and PDF-to-Excel checking.
5. **Manual review.** An invoice goes to review when it has an error or a field the system is not sure about.
6. **Corrections are kept.** Every manual change is stored with the old value, the new value, who made it and when. The checks run again after each change.
7. **Failures can be retried.** A failed step is tried again up to 3 times, then marked as failed, and can be reprocessed from the web page.
