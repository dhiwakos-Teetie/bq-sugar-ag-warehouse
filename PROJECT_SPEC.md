# Implementation Spec: Sugar & Ag Commodities Warehouse

## 1. Goal
Scaffold, implement, and test a complete, portfolio-ready **Sugar & Ag Commodities Data Warehouse** on Google BigQuery following `AGENTS.md` and `.agents/rules/bigquery-sql.md`.

## 2. Domain Logic & Synthetic Formulas
- **Synthetic Cane Deliveries (`stg_cane_deliveries`):**
  - Generate `ticket_id`, `delivery_date`, `zone_id`, `harvest_method` (`FRESH_CUT` 75%, `BURNT` 25%), `cane_weight_tons`, `ccs_pct`, `trash_impurity_pct`, `ingested_date`, `source_batch_id`.
  - Reflect realistic mock correlations: `BURNT` cane exhibits higher `trash_impurity_pct` (~8.8% mean vs ~4.2% for `FRESH_CUT`), and higher trash slightly reduces `ccs_pct`.
- **Derived Core Metrics (`fact_cane_deliveries`):**
  - `net_clean_cane_tons = cane_weight_tons * (1 - trash_impurity_pct / 100)`
  - `recoverable_sugar_tons = net_clean_cane_tons * (ccs_pct / 100)`
- **Synthetic Market Quotes (`stg_market_quotes` -> `fact_market_quotes`):**
  - Daily `SB=F` close price in cents/lb + `usd_thb_rate`.
  - Convert cents/lb to USD/metric ton (`close_price_cents_lb * 22.0462262 = sugar_price_usd_per_ton`), then multiply by `usd_thb_rate` for `sugar_price_thb_per_ton`.
- **Analytics & Feature Mart (`mart_zone_sugar_features_daily`):**
  - Daily zone aggregations: `delivery_loads`, `total_gross_cane_tons`, `total_recoverable_sugar_tons`, volume-weighted `weighted_avg_impurity_pct`, volume-weighted `weighted_avg_ccs_pct`, `burnt_cane_ratio`.
  - Joined with holiday-forward-filled `spot_sugar_thb_per_ton`, `rolling_7d_impurity_pct`, `rolling_14d_sugar_price_thb`, and `simulated_gross_sugar_value_thb`.

## 3. Step-by-Step Task Checklist
Update checkboxes (`[x]`) in this file as each milestone passes verification:

- [x] **Task 1: Project Setup** - Created directory structure, `requirements.txt`, `.env.example`, and `.gitignore`.
- [x] **Task 2: Synthetic Generator & Unit Tests** - Implement `ingestion/config.py`, `ingestion/generate_synthetic_data.py`, and `tests/test_generator.py`. Run `pytest` and verify 100% pass.
- [x] **Task 3: BigQuery Ingestion Script** - Implement `ingestion/load_to_bq.py` with CLI arguments (`--days`, `--dry-run-local` to export local Parquet/CSV preview into `data_preview/` when GCP credentials are absent).
- [x] **Task 4: BigQuery DDLs & Transformations** - Implement `sql/01_ddl_schemas_and_tables.sql`, `sql/02_merge_core_deliveries.sql`, `sql/03_merge_core_market_quotes.sql`, and `sql/04_mart_zone_sugar_features.sql`.
- [x] **Task 5: Data Quality Assertions** - Implement `tests/dq_assertions.sql` using BigQuery `ASSERT` statements to check duplicate keys, negative weights, and invalid percentages.
- [x] **Task 6: Portfolio README** - Expand `README.md` with architecture diagram, schema table, BigQuery cost-optimization rationale, and privacy disclaimer.

## 4. Constraints & Definition of Done
- Do NOT introduce heavy orchestrators (no Airflow/Spark setup yet) - keep Phase 1 purely focused on Python + BigQuery SQL.
- Ensure `--dry-run-local` works offline so any technical reviewer can run `python -m ingestion.load_to_bq --dry-run-local` and `pytest` immediately after cloning.