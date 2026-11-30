# Data

The full datasets are **not** in the repository (`data/raw/` and `data/build/` are gitignored). `data/seed/` holds small
synthetic files for tests and offline demos.

## Sources

| Data | Source | Used for |
|---|---|---|
| Brand to composition, price, pack size (245,366 brand variants after loading) | Kaggle "A-Z Medicine Dataset of India" by Shudhanshu Singh. License: see the dataset page on Kaggle. | BrandsTable |
| Jan Aushadhi products (official product list, 2,452 rows; 1,815 products loaded) | PMBJP / Pharmaceuticals & Medical Devices Bureau of India, official product list. Check the PMBJP website for terms of use. | GenericsTable |

## Download and load

1. Download the Kaggle dataset (CSV) into `data/raw/brands/az_medicines.csv`.
2. Download the PMBJP product list into `data/raw/pmbjp/pmbjp_products.csv` (xlsx also accepted).
3. Build local indexes:

```bash
.venv/bin/python scripts/load_brands.py   data/raw/brands/az_medicines.csv  --local data/build/brands.json
.venv/bin/python scripts/load_generics.py data/raw/pmbjp/pmbjp_products.csv --local data/build/generics.json
.venv/bin/python -m pipeline.cli --ocr-json tests/fixtures/rx_sample_3.ocr.json --real-data
```

4. Load into DynamoDB (writes to AWS; on-demand tables, batch writes):

```bash
.venv/bin/python scripts/load_brands.py   <file> --table <BrandsTableName>
.venv/bin/python scripts/load_generics.py <file> --table <GenericsTableName>
```

Use `--show-skipped N` to see example skipped rows per reason.

## What is skipped or flagged, and why

- **Brands:** rows are kept but flagged (never substituted): `truncated` (combination composition cut off by the source, about 26k rows), `name_mismatch` (name implies more salts than listed, about 8k rows), `unparsed` (a strength could not be parsed). Duplicate rows (same variant, composition and form, different pack) are merged, keeping the marketed row with the lowest per-unit price.
- **Generics:** strengths are parsed out of product names in several styles; rows that cannot be parsed unambiguously are skipped and counted, never guessed. DynamoDB layout: partition key `signature`, sort key `drug_code`.
- The loaders never invent data: failing closed means fewer matches, not wrong ones.
