# Dataset generator

Builds the labelled test and evaluation dataset. It covers every input type in Task 1 and every validation case in Task 3.

```bash
pip install -r datagen/requirements.txt
# DocILE "annotated-trainval" must be in data/docile (own access token, research licence;
# download script added in the delivery plan)
python -m datagen.generate --docile data/docile --out data/generated --samples-out samples
python -m datagen.verify data/generated   # checks every label against its file
```

A full build takes about 3 minutes on a laptop CPU and produces about 400 MB in `data/generated/` (git-ignored). Use `--size quick` for a small smoke build.

## Where the data comes from

| Source | Why |
|---|---|
| **DocILE val (500 real business documents, human-labelled)** | The main accuracy score. Real layouts, ~70% digital PDFs and ~30% scanned. |
| **Derived from DocILE** | New formats with the *same human labels*: PNG/JPG/multi-page TIFF renders; three degradation levels plus Augraphy scan artefacts (accuracy vs image quality); image-only "scanner" PDFs; a 50-invoice bundle (segmentation); a 1000-page / 749-invoice stress PDF built from the train split; CSV/XLSX/XLS exports of the labels; PDF↔Excel pairs with planted differences. |
| **Synthetic (Faker)** | Cases real data cannot give us with known answers: planted maths errors, missing fields, future dates, 5 locales (USD/GBP/EUR/INR, US and EU number formats, varied date formats), a 70-line multi-page invoice, several invoices in one PDF, and PDF↔PDF duplicates and mismatches. |
| **Corrupted** | Empty, truncated, bit-flipped, header-only, encrypted, wrong-content-for-extension, broken zip (xlsx), binary CSV, and an unsupported type (`.docx`). |

## Output

* `manifest.csv`: one row per file (id, format, category, source, expected status, expected validation issues, cross-check partner, sha256).
* `labels/<id>.json`: the ground truth. `invoices[]` holds `fields` (canonical expected values; `null` means the system must return null), `accept` (other acceptable raw strings, e.g. DocILE's vendor-name variants), `line_items`, page range or sheet+rows, and `expected_issues` (validation codes the system must raise).
* `samples/` (committed to the repo): 23 small, **fully synthetic** files with `labels.json`, for the demo and the README. DocILE content is never committed.

## Label conventions

* Amounts are strings with 2 decimals (`"1234.50"`), dates are ISO `YYYY-MM-DD`, and currency is ISO-4217.
* DocILE mapping: `document_id`→invoice_number, `date_issue`→invoice_date, `vendor_name`→supplier, `customer_billing_name`→customer (delivery name accepted), `amount_total_net`→subtotal, `amount_total_tax`→tax, `amount_total_gross` (else `amount_due`)→total, and `currency_code_amount_due`→currency. Where currency is unlabelled but the document's currency is known, both null and that code are accepted.
* DocILE dates are parsed month-first (mostly US documents), and the raw text is kept in `accept`.
* `expect_status`: `ok`, `failed`, `failed_or_review` (truncated or bit-flipped PDFs, where MuPDF may recover some pages), or `rejected` (HTTP 415).

## Contents of the default build

1,012 files and 2,280 labelled invoices: 655 PDF, 180 JPG, 102 PNG, 30 TIFF, 37 XLSX, 5 CSV, 2 XLS, 1 DOCX. The stress PDF alone contributes 749 invoices.
