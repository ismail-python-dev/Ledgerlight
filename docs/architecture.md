# Architecture

The system is six containers, all started by `docker compose up`. Everything runs on your own computer. The only call to the outside is to the AI model, and only in `live` or `record` mode.

## Diagram

```mermaid
flowchart LR
    user([User in a browser])

    subgraph compose[docker compose]
        fe["<b>frontend</b><br/>web app (Next.js)"]
        api["<b>api</b><br/>REST API (FastAPI)"]
        redis[("<b>redis</b><br/>job queue")]
        worker["<b>worker</b><br/>reads files, OCR,<br/>AI extraction, checks"]
        pg[("<b>postgres</b><br/>database<br/>(PostgreSQL + pgvector)")]
        s3[("<b>s3</b><br/>file storage<br/>(SeaweedFS)")]
    end

    llm{{"AI model<br/>(OpenRouter)"}}

    user --> fe
    fe -->|adds the API key| api
    api -->|adds jobs| redis
    redis -->|gives jobs| worker
    api <--> pg
    api <--> s3
    worker <--> pg
    worker <--> s3
    worker -.->|invoice text| llm
```

## The six parts

| Part | Job |
|---|---|
| `frontend` | The web app. It passes requests to the API and adds the API key on the server, so the key never reaches the browser. |
| `api` | Takes uploads, answers questions about documents and invoices, and runs search. |
| `redis` | The waiting line. The API puts jobs in; the worker takes them out. |
| `worker` | Does the slow work in the background: reading, OCR, AI extraction, checks and indexing. |
| `postgres` | The database: file details, page text, invoices, problems found, corrections and history. |
| `s3` | Stores the uploaded files and page pictures. It is SeaweedFS, a free storage program that runs locally. |

## What happens to an uploaded file

1. **Upload.** The API checks the file type and size. A wrong type is refused. The exact same file uploaded twice returns the existing record.
2. **Store and queue.** The file goes to storage, a row is added to the database, and a job is put in the queue. The API answers at once.
3. **Read.** The worker reads each page: text from digital PDFs, OCR for scans and pictures, rows for spreadsheets. Pages are read in parallel.
4. **Split.** A long PDF is cut into separate invoices.
5. **Extract.** Spreadsheets with clear headers are mapped directly. Everything else goes to the AI, one call per invoice.
6. **Check.** The rules run, and duplicates and mismatched copies are looked up. Invoices with problems are marked for review.
7. **Index.** The text is prepared for keyword search and search by meaning.

Each step is saved in the `processing_jobs` table with its time and any error. This is the history shown in the web app.

## Security

* Every API route needs the API key.
* Uploads are limited to 200 MB and 2,000 pages, and the file's content must match its type.
* Requests are limited to 120 per minute.
* Containers do not run as the admin user. Secrets are only in `.env`, which is not in the repository.

## Reliability

* A step that fails for a passing reason (for example the AI is busy) is tried again, up to 3 times.
* A broken file fails at once with a clear reason and is not retried.
* If one invoice in a long PDF fails, only that invoice is marked; the rest of the document is kept.
* A failed document can be run again from the web app or the API.

The reasons for the main choices are in [design.md](design.md).
