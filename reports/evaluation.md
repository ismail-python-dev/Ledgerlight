# Evaluation report

All numbers here were measured by running the system on a test set with known correct answers. The code that measures them is in `backend/evaluation/`. Results for each file are in the CSV files in `reports/evaluation/`.

## The test set

1,012 files with 2,280 invoices. Each file has a label that says what the system should return.

| Part | Files | What it is |
|---|---|---|
| Real invoices | 531 | PDFs from DocILE, a public research set of real business documents with human-made labels |
| Made from the real invoices | 366 | The same invoices as pictures, bad scans, long joined PDFs and spreadsheets |
| Synthetic | 101 | Fake invoices with problems planted on purpose (wrong total, missing field and so on) |
| Broken | 14 | Empty, cut, locked or wrongly named files |

DocILE documents are not in this repository; their licence does not allow sharing them. The generator in `datagen/` rebuilds the set.

## How it was measured

The free AI model allows about 50 calls a day, so the test was done in two rounds.

1. **All 1,012 files, without the AI.** This tests every step except the AI: reading files, OCR, splitting long PDFs, reading spreadsheets and the checking rules.
2. **90 files, through the whole system with the AI.** Files are uploaded through the API like a real user would do. 84 of the 90 were run; the AI quota ran out before the last 6.

A field counts as correct when it matches the label. Amounts are compared as numbers and dates as dates. If the label is empty and the system returns a value, that counts as "invented".

## Main results

| What | Result |
|---|---|
| Files handled as expected (round 1) | 1,012 of 1,012 |
| Good files that failed (round 2) | 0 of 70 |
| Broken files refused or failed with a clear reason | 14 of 14 |
| Accuracy on spreadsheets (no AI needed) | 100% over 518 invoices |
| Accuracy on synthetic PDFs (AI) | 100% over 23 invoices |
| Accuracy on real DocILE PDFs and pictures (AI) | 61.5% over 39 invoices; 67.6% if values that are on the page but missing from the label count as correct |
| Planted problems caught by the rules, on correct values | 39 of 39 |
| Planted problems caught through the whole system | 11 of 12 |
| False errors on clean invoices | 0 of 62 |
| 1,000-page PDF with 749 invoices, cut into the right pages | 89.5% |
| Time to read a digital PDF page | about 0.01 seconds |
| Time to OCR a page | about 1.5 to 2.7 seconds |
| Time for one document with the live AI | 28 seconds (median); almost all of it is waiting for the free AI |
| Time for one document with a saved AI answer | 1 to 5 seconds |

## Known weak points

* **Bad scans and photos.** This is the main limit. On badly damaged pictures the OCR reads almost no text, so most fields come back empty. The system does not guess in that case; it sends the invoice to review. Accuracy on the same 5 real invoices goes from about 65% on the original PDF to 37.5% on the worst pictures.
* **Supplier and customer names on real invoices.** These are the fields with the most errors. Many real invoices name more than one company (for example a client and a billing agency), and the label picks one while the AI picks the other.
* **Invoice date.** Missed on 14 of 39 real invoices. This was not looked into further.
* **OCR digit mix-ups.** A few cases of 0 read as O, or 1 read as 2. A wrong digit in an amount is caught by the sum checks only when the invoice also lists items or a subtotal.
* **One missed cross-check.** A PDF and its Excel copy were not matched, because the AI read a brand name as the supplier and the Excel had the legal name.
* **Splitting long PDFs.** In the 1,000-page PDF, 36 invoice borders were missed and 10 were added by mistake.

## Limits of this evaluation

* The AI round is small (84 files, 39 real invoices), so its accuracy number is a rough guide, not an exact rate.
* The spreadsheets, planted problems and damaged pictures are generated. They are cleaner than real-world exports and phone photos.
* Times were measured on one laptop without a graphics card.

## How to run it again

```bash
python -m datagen.generate --docile data/docile --out data/generated --samples-out samples
docker compose -f docker-compose.yml -f docker-compose.eval.yml up -d --build
docker compose exec api python -m evaluation components      # round 1: all files, no AI
docker compose exec api python -m evaluation system --reset   # round 2: 90 files with the AI
docker compose exec api python -m evaluation report           # writes the summary tables
```
