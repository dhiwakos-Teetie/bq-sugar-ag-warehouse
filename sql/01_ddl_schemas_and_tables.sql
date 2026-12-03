-- ============================================================================
-- 01_ddl_schemas_and_tables.sql
-- Medallion Data Warehouse DDLs for Sugar & Ag Commodities on Google BigQuery
-- Layers: stg_sugar_ag -> core_sugar_ag -> mart_sugar_ag
-- Location: asia-southeast1 (Singapore)
-- ============================================================================

-- ----------------------------------------------------------------------------
-- 1. Create Schemas (Datasets)
-- ----------------------------------------------------------------------------
CREATE SCHEMA IF NOT EXISTS `stg_sugar_ag`
OPTIONS (
  location = 'asia-southeast1',
  description = 'Staging layer: append-only raw synthetic cane telemetry and commodity market quotes.'
);

CREATE SCHEMA IF NOT EXISTS `core_sugar_ag`
OPTIONS (
  location = 'asia-southeast1',
  description = 'Core layer: deduplicated, conformed, partition-filtered fact tables.'
);

CREATE SCHEMA IF NOT EXISTS `mart_sugar_ag`
OPTIONS (
  location = 'asia-southeast1',
  description = 'Mart layer: analytics-ready daily zone sugar features and rolling time-series signals.'
);

-- ----------------------------------------------------------------------------
-- 2. Staging Layer Tables (Partitioned by ingested_date, 90-day retention)
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS `stg_sugar_ag.stg_cane_deliveries` (
  ticket_id STRING NOT NULL OPTIONS (description = 'Synthetic delivery ticket natural key'),
  delivery_date DATE NOT NULL OPTIONS (description = 'Business date of cane delivery'),
  zone_id STRING NOT NULL OPTIONS (description = 'Synthetic agricultural harvest zone identifier'),
  harvest_method STRING NOT NULL OPTIONS (description = 'Harvesting method: FRESH_CUT or BURNT'),
  cane_weight_tons FLOAT64 NOT NULL OPTIONS (description = 'Gross cane truckload weight in metric tons'),
  ccs_pct FLOAT64 NOT NULL OPTIONS (description = 'Commercial Cane Sugar percentage'),
  trash_impurity_pct FLOAT64 NOT NULL OPTIONS (description = 'Trash and extraneous matter percentage'),
  ingested_date DATE NOT NULL OPTIONS (description = 'Batch ingestion partition date'),
  source_batch_id STRING NOT NULL OPTIONS (description = 'Deterministic ingestion batch identifier')
)
PARTITION BY ingested_date
OPTIONS (
  partition_expiration_days = 90,
  description = 'Raw append-only synthetic cane delivery telemetry.'
);

CREATE TABLE IF NOT EXISTS `stg_sugar_ag.stg_market_quotes` (
  trade_date DATE NOT NULL OPTIONS (description = 'Trading day date (weekdays only)'),
  commodity_ticker STRING NOT NULL OPTIONS (description = 'Commodity ticker symbol, e.g. SB=F'),
  close_price_cents_lb FLOAT64 NOT NULL OPTIONS (description = 'Daily close price in US cents per pound'),
  usd_thb_rate FLOAT64 NOT NULL OPTIONS (description = 'Daily USD to THB exchange rate'),
  ingested_date DATE NOT NULL OPTIONS (description = 'Batch ingestion partition date'),
  source_batch_id STRING NOT NULL OPTIONS (description = 'Deterministic ingestion batch identifier')
)
PARTITION BY ingested_date
OPTIONS (
  partition_expiration_days = 90,
  description = 'Raw append-only daily sugar commodity market quotes and FX rates.'
);

-- ----------------------------------------------------------------------------
-- 3. Core Layer Fact Tables (Business-date partitioned, require_partition_filter)
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS `core_sugar_ag.fact_cane_deliveries` (
  ticket_id STRING NOT NULL OPTIONS (description = 'Deduplicated delivery ticket primary key'),
  delivery_date DATE NOT NULL OPTIONS (description = 'Business event partition date'),
  zone_id STRING NOT NULL OPTIONS (description = 'Synthetic agricultural harvest zone identifier'),
  harvest_method STRING NOT NULL OPTIONS (description = 'Harvesting method: FRESH_CUT or BURNT'),
  cane_weight_tons FLOAT64 NOT NULL OPTIONS (description = 'Gross cane weight in metric tons'),
  ccs_pct FLOAT64 NOT NULL OPTIONS (description = 'Commercial Cane Sugar percentage'),
  trash_impurity_pct FLOAT64 NOT NULL OPTIONS (description = 'Trash/impurity percentage'),
  net_clean_cane_tons FLOAT64 NOT NULL OPTIONS (description = 'Derived clean cane tons = cane_weight_tons * (1 - trash_impurity_pct / 100)'),
  recoverable_sugar_tons FLOAT64 NOT NULL OPTIONS (description = 'Derived recoverable sugar tons = net_clean_cane_tons * (ccs_pct / 100)'),
  ingested_date DATE NOT NULL OPTIONS (description = 'Latest staging ingestion date'),
  source_batch_id STRING NOT NULL OPTIONS (description = 'Latest staging source batch identifier'),
  updated_at TIMESTAMP NOT NULL OPTIONS (description = 'UTC timestamp when record was merged into Core')
)
PARTITION BY delivery_date
CLUSTER BY zone_id, harvest_method
OPTIONS (
  require_partition_filter = TRUE,
  description = 'Conformed, deduplicated cane delivery facts with derived clean cane and recoverable sugar metrics.'
);

CREATE TABLE IF NOT EXISTS `core_sugar_ag.fact_market_quotes` (
  trade_date DATE NOT NULL OPTIONS (description = 'Trading date partition key'),
  commodity_ticker STRING NOT NULL OPTIONS (description = 'Commodity ticker symbol, e.g. SB=F'),
  close_price_cents_lb FLOAT64 NOT NULL OPTIONS (description = 'Daily close price in US cents per pound'),
  usd_thb_rate FLOAT64 NOT NULL OPTIONS (description = 'Daily USD/THB exchange rate'),
  sugar_price_usd_per_ton FLOAT64 NOT NULL OPTIONS (description = 'Converted sugar price in USD per metric ton (cents/lb * 22.0462262)'),
  sugar_price_thb_per_ton FLOAT64 NOT NULL OPTIONS (description = 'Converted sugar price in THB per metric ton'),
  ingested_date DATE NOT NULL OPTIONS (description = 'Latest staging ingestion date'),
  source_batch_id STRING NOT NULL OPTIONS (description = 'Latest staging source batch identifier'),
  updated_at TIMESTAMP NOT NULL OPTIONS (description = 'UTC timestamp when record was merged into Core')
)
PARTITION BY trade_date
CLUSTER BY commodity_ticker
OPTIONS (
  require_partition_filter = TRUE,
  description = 'Conformed, deduplicated global sugar market quotes converted to USD and THB per metric ton.'
);

-- ----------------------------------------------------------------------------
-- 4. Mart Layer Table (Daily Zone Sugar Features & Rolling Signals)
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS `mart_sugar_ag.mart_zone_sugar_features_daily` (
  feature_date DATE NOT NULL OPTIONS (description = 'Daily feature partition date'),
  zone_id STRING NOT NULL OPTIONS (description = 'Synthetic agricultural harvest zone identifier'),
  delivery_loads INT64 NOT NULL OPTIONS (description = 'Number of cane delivery loads on feature_date'),
  total_gross_cane_tons FLOAT64 NOT NULL OPTIONS (description = 'Total gross cane tonnage delivered'),
  total_recoverable_sugar_tons FLOAT64 NOT NULL OPTIONS (description = 'Total derived recoverable sugar tonnage'),
  weighted_avg_impurity_pct FLOAT64 OPTIONS (description = 'Volume-weighted average trash impurity percentage'),
  weighted_avg_ccs_pct FLOAT64 OPTIONS (description = 'Volume-weighted average Commercial Cane Sugar percentage'),
  burnt_cane_ratio FLOAT64 OPTIONS (description = 'Share of burnt cane deliveries (0.0 to 1.0)'),
  spot_sugar_thb_per_ton FLOAT64 OPTIONS (description = 'Holiday/weekend forward-filled SB=F sugar price in THB/metric ton'),
  rolling_7d_impurity_pct FLOAT64 OPTIONS (description = '7-day calendar rolling average of weighted_avg_impurity_pct per zone'),
  rolling_14d_sugar_price_thb FLOAT64 OPTIONS (description = '14-day calendar rolling average of spot_sugar_thb_per_ton'),
  simulated_gross_sugar_value_thb FLOAT64 OPTIONS (description = 'Simulated gross sugar value = total_recoverable_sugar_tons * spot_sugar_thb_per_ton'),
  updated_at TIMESTAMP NOT NULL OPTIONS (description = 'UTC timestamp when mart row was merged')
)
PARTITION BY feature_date
CLUSTER BY zone_id
OPTIONS (
  description = 'Daily zone-level analytics and ML feature mart combining cane telemetry with forward-filled market signals.'
);
