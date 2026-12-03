# Sugar & Ag Commodities Warehouse on Google BigQuery

An end-to-end, cost-optimized **Medallion Data Warehouse** (`stg_sugar_ag` -> `core_sugar_ag` -> `mart_sugar_ag`) and **ML Feature Mart** built on **Google BigQuery**, integrating global sugar commodity market signals (`ICE Sugar No. 11: SB=F`, `USD/THB`) with **100% synthetic agricultural harvesting telemetry** (cane tonnage, Commercial Cane Sugar `CCS%`, and trash/impurity percentage).

> **Data Privacy Disclaimer:** All agricultural, zone (`ZONE_NE_01`, `ZONE_CENTRAL_01`, etc.), delivery, and quality metrics in this repository are **100% synthetically generated** using deterministic statistical distributions (`seed=42`). No real company names, mill names, farmer PII, GPS coordinates, or proprietary pricing formulas are used.

---

## Architecture Overview

```mermaid
flowchart LR
    A["Synthetic Python Generator<br/>(seed=42, Pandas/NumPy)"] --> B["Batch Loader<br/>load_to_bq.py<br/>(Free WRITE_APPEND / --dry-run-local)"]
    B --> C["Staging Layer (stg_sugar_ag)<br/>Partitioned: ingested_date<br/>90-day auto-expiration"]
    C --> D["Core Layer (core_sugar_ag)<br/>Partitioned: delivery_date / trade_date<br/>Clustered + require_partition_filter"]
    D --> E["Feature Mart (mart_sugar_ag)<br/>Daily Zone Aggregations<br/>Forward-fill + Rolling 7d/14d"]
    D --> F["SQL Data Quality<br/>dq_assertions.sql (ASSERT)"]
    E --> F
```

---

## Medallion Schema Design

| Layer | Table | Partition Key | Cluster Keys | Key Engineering Patterns |
|---|---|---|---|---|
| **Staging** | `stg_sugar_ag.stg_cane_deliveries` | `ingested_date` (90d TTL) | — | Append-only free batch load (`WRITE_APPEND`) |
| **Staging** | `stg_sugar_ag.stg_market_quotes` | `ingested_date` (90d TTL) | — | Weekday-only market quotes (`SB=F`, `USD/THB`) |
| **Core** | `core_sugar_ag.fact_cane_deliveries` | `delivery_date` (filter required) | `zone_id, harvest_method` | Deduplicated `MERGE`, derived `net_clean_cane_tons` & `recoverable_sugar_tons` |
| **Core** | `core_sugar_ag.fact_market_quotes` | `trade_date` (filter required) | `commodity_ticker` | Deduplicated `MERGE`, unit conversion (`cents/lb * 22.0462262 -> USD/ton -> THB/ton`) |
| **Mart** | `mart_sugar_ag.mart_zone_sugar_features_daily` | `feature_date` | `zone_id` | Volume-weighted `CCS%` & `trash%`, weekend forward-fill (`LAST_VALUE IGNORE NULLS`), calendar `RANGE BETWEEN` 7d/14d windows |

---

## BigQuery Cost-Optimization Engineering

1. **Free Batch Loading:** Uses `load_table_from_dataframe` (`WRITE_APPEND`) instead of paid Streaming Inserts.
2. **Partition Pruning on `MERGE`:** Every `MERGE` declares `run_start_date` and `run_end_date` and filters `T.<partition_col> BETWEEN run_start_date AND run_end_date` inside the `ON` clause so BigQuery scans only affected partitions.
3. **Mandatory Partition Filters:** Core fact tables enforce `require_partition_filter = TRUE` to prevent accidental full-table scans.
4. **Automatic Storage Hygiene:** Staging tables expire partitions after `90` days (`partition_expiration_days = 90`).
5. **Safe Arithmetic & Calendar Rolling Windows:** Uses `SAFE_DIVIDE` to prevent divide-by-zero errors and `UNIX_DATE(feature_date) RANGE BETWEEN N PRECEDING AND CURRENT ROW` for sparse-date rolling windows.

---

## Repository Structure

```text
bq-sugar-ag-warehouse/
├── ingestion/
│   ├── config.py                    # Env var loader & BigQuery dataset config
│   ├── generate_synthetic_data.py   # Deterministic synthetic telemetry & market generator
│   ├── load_to_bq.py                # BigQuery batch loader + offline --dry-run-local mode
│   ├── run_pipeline.py              # End-to-end pipeline runner with SQL --dry-run estimator
│   └── build_dashboard.py           # Self-contained interactive HTML analytics dashboard builder
├── sql/
│   ├── 01_ddl_schemas_and_tables.sql
│   ├── 02_merge_core_deliveries.sql
│   ├── 03_merge_core_market_quotes.sql
│   ├── 04_mart_zone_sugar_features.sql
│   └── 05_bqml_sugar_yield_model.sql
├── tests/
│   ├── test_generator.py            # Pytest suite (schema, bounds, domain correlations)
│   ├── test_pipeline.py             # Pytest suite (pipeline SQL plan & CLI flags)
│   └── dq_assertions.sql            # BigQuery SQL ASSERT checks
├── Dockerfile                       # Serverless container for Cloud Run Jobs + Scheduler
├── .github/workflows/ci.yml         # Automated pytest & offline dry-run CI
├── .env.example
└── requirements.txt
```

---

## Quick Start (Local Offline Verification — No GCP Required)

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt

# 1. Run unit tests (schema, value bounds, FRESH_CUT vs BURNT correlations, determinism)
pytest tests/ -v

# 2. Generate local Parquet & CSV previews in data_preview/
python -m ingestion.load_to_bq --days 30 --dry-run-local

# 3. Build interactive HTML analytics dashboard (open data_preview/dashboard.html in browser)
python -m ingestion.build_dashboard --days 60
```

---

## Running on Google BigQuery

1. Copy `.env.example` to `.env` and set your `GCP_PROJECT_ID` (never commit `.env` or JSON keys):
   ```powershell
   Copy-Item .env.example .env
   ```
2. Authenticate with Application Default Credentials (`gcloud auth application-default login`).
3. Create schemas & tables:
   ```powershell
   Get-Content sql/01_ddl_schemas_and_tables.sql -Raw | bq query --use_legacy_sql=false --location=asia-southeast1
   ```
4. Load synthetic staging data via free BigQuery batch load:
   ```powershell
   python -m ingestion.load_to_bq --days 30
   ```
5. Dry-run and execute Core & Mart SQL transformations + Data Quality assertions:
   ```powershell
   # Option A: Single-command Python pipeline runner (with optional BigQuery ML)
   python -m ingestion.run_pipeline --sql-only --dry-run
   python -m ingestion.run_pipeline --days 30 --run-bqml

   # Option B: Direct bq CLI execution
   Get-Content sql/02_merge_core_deliveries.sql -Raw | bq query --use_legacy_sql=false
   Get-Content sql/03_merge_core_market_quotes.sql -Raw | bq query --use_legacy_sql=false
   Get-Content sql/04_mart_zone_sugar_features.sql -Raw | bq query --use_legacy_sql=false
   Get-Content tests/dq_assertions.sql -Raw | bq query --use_legacy_sql=false
   Get-Content sql/05_bqml_sugar_yield_model.sql -Raw | bq query --use_legacy_sql=false
   ```

---

## Verified Live BigQuery Results (`asia-southeast1`)

- **Free Batch Load:** 9,000 cane deliveries + 44 weekday market quotes loaded in `0s` (\$0.00).
- **Partition-Pruned Query Cost:** 7-day aggregation over `core_sugar_ag.fact_cane_deliveries` scanned only **`36,767 bytes` (~36 KB)**.
- **Data Quality Assertions:** **6/6 BigQuery `ASSERT`** checks passed (`0` duplicates, `0` out-of-bounds values).
- **BigQuery ML (`mart_sugar_ag.bqml_ccs_yield_predictor`):** Trained `LINEAR_REG` in `8s` inside BigQuery (`MAE = 0.1226 CCS%`, `RMSE = 0.1550 CCS%`, `R² = 0.4644`).

---

## Serverless Automation (Cloud Run Jobs + Cloud Scheduler)

Build and schedule the daily incremental pipeline using the included [Dockerfile](Dockerfile) without running idle VMs or Composer clusters:

```bash
gcloud builds submit --tag gcr.io/$GCP_PROJECT_ID/sugar-ag-pipeline
gcloud run jobs create sugar-ag-daily-job \
  --image gcr.io/$GCP_PROJECT_ID/sugar-ag-pipeline \
  --region asia-southeast1 \
  --set-env-vars GCP_PROJECT_ID=$GCP_PROJECT_ID,BQ_LOCATION=asia-southeast1
```
