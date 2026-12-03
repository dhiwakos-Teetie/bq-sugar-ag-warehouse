# Project Context: Sugar & Ag Commodities Warehouse on Google BigQuery

## Overview
Production-grade Data Engineering portfolio project implementing a 3-layer Medallion Data Warehouse (`stg_sugar_ag` -> `core_sugar_ag` -> `mart_sugar_ag`) on Google BigQuery. It integrates global sugar market signals (`ICE Sugar No. 11: SB=F`, `USD/THB`) with 100% synthetic agricultural harvesting telemetry (cane tonnage, Commercial Cane Sugar `CCS%`, and trash/impurity percentage).

## Strict Privacy & Security Guardrails (CRITICAL)
- NEVER use real company names, mill names, farmer PII, GPS coordinates, or proprietary pricing formulas.
- ALL agricultural metrics (`cane_weight_tons`, `ccs_pct`, `trash_impurity_pct`) and `zone_id` values (`ZONE_NE_01`, `ZONE_CENTRAL_01`, etc.) MUST be synthetically generated using statistical distributions.
- NEVER hardcode GCP service account keys or credentials. Always read `GCP_PROJECT_ID` and `BQ_LOCATION` (default `asia-southeast1`) from environment variables.

## Repository Layout
- `ingestion/config.py` - Environment variable loader and dataset configuration.
- `ingestion/generate_synthetic_data.py` - Pure Python/Pandas deterministic synthetic generator (`seed=42`).
- `ingestion/load_to_bq.py` - Idempotent BigQuery Staging loader (`WRITE_APPEND` with `ingested_date` partitioning).
- `sql/01_ddl_schemas_and_tables.sql` - BigQuery schemas and table DDLs across Staging, Core, and Mart layers.
- `sql/02_merge_core_deliveries.sql` - Deduplicated, partition-pruned `MERGE` into `core_sugar_ag.fact_cane_deliveries`.
- `sql/03_merge_core_market_quotes.sql` - Deduplicated, partition-pruned `MERGE` into `core_sugar_ag.fact_market_quotes`.
- `sql/04_mart_zone_sugar_features.sql` - Daily feature mart with weekend forward-fill and rolling 7d/14d windows.
- `tests/test_generator.py` - Pytest suite validating schema, value bounds, and correlation logic.
- `tests/dq_assertions.sql` - BigQuery SQL data quality assertions (uniqueness, null checks, range bounds).
- `README.md` - Portfolio-ready documentation explaining architecture, cost optimization, and setup.

## Coding Standards (KISS Principle)
- **Python:** Python 3.11+, strict PEP8, complete type hints (`typing`), modular pure functions, zero unnecessary third-party frameworks.
- **SQL:** GoogleSQL (BigQuery Standard SQL), CTE-first structure, explicit column lists (never `SELECT *`).

## Verification Commands
- Run Python unit tests: `pytest tests/ -v`
- Validate offline preview generation: `python -m ingestion.load_to_bq --dry-run-local`
- Validate SQL syntax & bytes scanned: `bq query --use_legacy_sql=false --dry_run < sql/02_merge_core_deliveries.sql`