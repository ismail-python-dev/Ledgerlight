# Ledgerlight: AI document intelligence for invoices

Ledgerlight reads invoices and receipts, pulls out the important fields with an AI model, checks the numbers, marks what a person should look at, and makes everything searchable.

It accepts PDF, JPG, PNG, TIFF, XLSX, XLS and CSV files, including scans, poor photos, very long PDFs and broken files.

Everything runs on your own computer with Docker, using free and open-source tools. The only outside service is a free AI model, and the demo works without it.

More detail: [architecture](docs/architecture.md) · [design notes](docs/design.md) · [database schema](docs/database-schema.md) · [evaluation report](reports/evaluation.md) · [test results](reports/test-results.md)

## Setup

You need Docker Desktop, about 6 GB of free disk and 8 GB of memory. No graphics card is needed.

```bash
git clone https://github.com/ismail-python-dev/Ledgerlight.git && cd Ledgerlight
cp .env.example .env          # the default settings work as they are
docker compose up -d --build  # the first build takes about 5-10 minutes
```

Then open:

* Web app: http://localhost:3000
* API docs: http://localhost:8000/docs (click **Authorize** and enter the `API_KEY` from `.env`)

`docker compose ps` should show six healthy containers: `postgres`, `redis`, `s3`, `api`, `worker` and `frontend`. The database tables are created automatically.

## Try it

Drag the files from [`samples/`](samples/) into the web app. They are 24 synthetic (fake) invoices. Their AI answers are saved in this repository, so they work without an API key.

| Files | What they show |
|---|---|
| `synth_pdf_0001-0003.pdf` | Normal digital PDFs |
| `synth_scan_0001.pdf`, `image_sample.png/.jpg/.tiff` | Reading text from scans and pictures (OCR) |
| `synth_csv_*`, `synth_xlsx_*`, `synth_xls_0001.xls` | Spreadsheets in different layouts |
| `synth_long_0001.pdf` | One invoice over 3 pages with 70 item lines |
| `synth_bundle_0001.pdf` | 8 invoices in one PDF, split automatically |
| `synth_pdf_0033/0039/0057/0051.pdf` | Planted problems: wrong total, items that do not add up, missing invoice number, no tax line |
| `cross_pdf_pdf_0002_b.pdf`, `cross_pdf_pdf_0003_b.pdf` | PDF against PDF: a duplicate, and a copy with a changed total |
| `cross_pdf_excel_0001_b.xlsx` (with `synth_pdf_0001.pdf`) | PDF against Excel: the same invoice with a changed total |
| `corrupt_0002.pdf`, `corrupt_0006.pdf`, `corrupt_0010.xlsx` | Broken files that fail with a clear reason |

After uploading you can open a document to see the fields next to the original page, correct a value under **Needs review**, reprocess a failed document, and search.

To empty the database and start again: `docker compose exec api python -m scripts.reset_demo --yes`

## Using your own files

The setting `LLM_MODE` in `.env` decides how the AI is used:

| Mode | What it does |
|---|---|
| `replay` (default) | Never calls the AI. Uses saved answers, which exist for the sample files. Spreadsheets with clear headers need no AI at all. |
| `live` | Calls the AI for every invoice. Use this for your own files. |
| `record` | Calls the AI and saves each answer, so the file works in `replay` later. |

For your own files, get a free key at https://openrouter.ai/settings/keys and set these two lines in `.env`:

```
OPENROUTER_API_KEY=sk-or-v1-...
LLM_MODE=live
```

Then run `docker compose up -d api worker`. The free model allows about 50 calls a day. Another model can be used by changing `LLM_BASE_URL` and `LLM_MODEL`.

## How it works

1. **Upload.** The file type and size are checked, the file is stored, and the API answers at once. The slow work happens in the background.
2. **Read.** Digital PDFs give their text directly. Scans and pictures go through OCR. Spreadsheets are read sheet by sheet.
3. **Split.** A long PDF is cut into separate invoices.
4. **Extract.** The AI returns the invoice number, date, supplier, customer, subtotal, tax, total, currency and item lines as JSON. A value that is not in the file stays empty; it is not guessed.
5. **Check.** Rules look for missing fields, sums that do not add up, duplicates, and copies of the same invoice that disagree (PDF against PDF, or PDF against Excel). An invoice with an error, or a field the system is not sure about, is marked for review.
6. **Search.** The text is indexed for search by keyword and by meaning.

Each step is logged. A step that fails is tried again, and a document that still fails can be reprocessed.

## API

Every `/api` route needs the header `X-API-Key`. The full list with examples is at http://localhost:8000/docs.

| Route | Purpose |
|---|---|
| `POST /api/documents` | Upload one or more files |
| `GET /api/documents/{id}/status` | Processing status |
| `GET /api/documents/{id}` | A document with its pages, invoices and history |
| `GET /api/invoices/{id}` | Extracted fields, item lines, problems found and corrections |
| `PATCH /api/invoices/{id}` | Correct values by hand; the checks run again |
| `GET /api/search` | Search by keyword, by meaning, or both, with filters |
| `POST /api/documents/{id}/reprocess` | Run a failed document again |

## Tests

```bash
docker compose run --rm api pytest      # backend, 248 tests
cd frontend && npm ci && npm test       # frontend
cd frontend && npx playwright install chromium && npm run e2e   # browser tests, against the running system
```

Results are in [reports/test-results.md](reports/test-results.md).

## Measured results

Measured on 1,012 labelled files (2,280 invoices): real invoices from [DocILE](https://github.com/rossumai/docile), versions of them as pictures, bad scans and spreadsheets, synthetic invoices with planted problems, and broken files. The full report is in [reports/evaluation.md](reports/evaluation.md).

| What | Result |
|---|---|
| Files handled as expected | 1,012 of 1,012 |
| Good files that failed | 0 of 70 |
| Accuracy on spreadsheets (no AI) | 100% |
| Accuracy on synthetic PDFs (AI) | 100% |
| Accuracy on real PDFs and pictures (AI) | 61.5% |
| Planted problems caught | 39 of 39 by the rules; 11 of 12 through the whole system |
| 1,000-page PDF split into the right invoices | 89.5% |
| Time per document with the live free AI | 28 seconds (median) |

## Security and scaling

* An API key is needed on every route, and it is never sent to the browser.
* Uploads are checked by type, size and page count, and requests are rate-limited.
* Secrets are kept only in `.env`, which is not in the repository.
* More workers can be added with `docker compose up -d --scale worker=4`.

## Folders

```
backend/app/        the API, file reading, AI extraction, checks and search
backend/tests/      backend tests
backend/evaluation/ the code that measures accuracy and speed
backend/fixtures/   saved AI answers for the sample files
frontend/           the web app and its tests
datagen/            the script that builds the test set
samples/            24 synthetic demo files
docs/               architecture, design notes, database schema
reports/            evaluation report and test results
```

## Limits

* **Bad scans.** OCR on badly damaged pictures is the main limit on accuracy.
* **Free AI quota.** About 50 calls a day, so many files need a model with a higher limit.
* **One shared API key.** There are no user accounts.
