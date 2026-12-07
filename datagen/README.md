# Dataset generator

Builds the test set used for the tests and the evaluation: 1,012 files with 2,280 invoices, each with a label that holds the correct answer.

## How to run it

```bash
pip install -r datagen/requirements.txt
python -m datagen.generate --docile data/docile --out data/generated --samples-out samples
python -m datagen.verify data/generated   # checks every label against its file
```

DocILE must be downloaded first into `data/docile`, with your own access (https://github.com/rossumai/docile). A full build takes about 3 minutes and makes about 400 MB in `data/generated/`. Use `--size quick` for a small build.

## Where the data comes from

| Source | What it gives |
|---|---|
| **DocILE** | 500 real business documents with human-made labels. The main test of accuracy. |
| **Made from DocILE** | The same invoices as PNG, JPG and TIFF pictures, damaged scans, long joined PDFs (one with 1,000 pages), spreadsheets, and PDF and Excel pairs with planted differences. |
| **Synthetic** | Fake invoices with known problems: wrong totals, missing fields, future dates, several number and date formats, duplicates. |
| **Broken files** | Empty, cut, locked, wrongly named and unsupported files. |

## What it writes

* `manifest.csv`: one row per file, with its type, source and the result the system should give.
* `labels/<id>.json`: the correct answer for each file. An empty value means the system must also return empty.
* `samples/`: 24 small synthetic files for the demo. Only these are in the repository; DocILE content never is.

In the labels, amounts have 2 decimals (`"1234.50"`), dates are `YYYY-MM-DD` and currencies are 3-letter codes.
