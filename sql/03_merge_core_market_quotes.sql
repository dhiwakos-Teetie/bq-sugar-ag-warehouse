-- ============================================================================
-- 03_merge_core_market_quotes.sql
-- Idempotent, partition-pruned MERGE from stg_sugar_ag.stg_market_quotes
-- into core_sugar_ag.fact_market_quotes.
-- Conversion factor: 1 metric ton = 2204.62262 lbs -> cents/lb * 22.0462262 = USD/ton
-- ============================================================================

DECLARE run_start_date DATE DEFAULT DATE_SUB(CURRENT_DATE(), INTERVAL 35 DAY);
DECLARE run_end_date DATE DEFAULT CURRENT_DATE();

MERGE INTO `core_sugar_ag.fact_market_quotes` AS T
USING (
  WITH deduplicated_quotes AS (
    SELECT
      trade_date,
      commodity_ticker,
      close_price_cents_lb,
      usd_thb_rate,
      ingested_date,
      source_batch_id
    FROM `stg_sugar_ag.stg_market_quotes`
    WHERE trade_date BETWEEN run_start_date AND run_end_date
    QUALIFY ROW_NUMBER() OVER (
      PARTITION BY trade_date, commodity_ticker
      ORDER BY ingested_date DESC, source_batch_id DESC
    ) = 1
  ),
  converted_quotes AS (
    SELECT
      trade_date,
      commodity_ticker,
      close_price_cents_lb,
      usd_thb_rate,
      close_price_cents_lb * 22.0462262 AS sugar_price_usd_per_ton,
      (close_price_cents_lb * 22.0462262) * usd_thb_rate AS sugar_price_thb_per_ton,
      ingested_date,
      source_batch_id,
      CURRENT_TIMESTAMP() AS updated_at
    FROM deduplicated_quotes
  )
  SELECT
    trade_date,
    commodity_ticker,
    close_price_cents_lb,
    usd_thb_rate,
    sugar_price_usd_per_ton,
    sugar_price_thb_per_ton,
    ingested_date,
    source_batch_id,
    updated_at
  FROM converted_quotes
) AS S
ON T.trade_date = S.trade_date
  AND T.commodity_ticker = S.commodity_ticker
  AND T.trade_date BETWEEN run_start_date AND run_end_date
WHEN MATCHED THEN
  UPDATE SET
    T.close_price_cents_lb = S.close_price_cents_lb,
    T.usd_thb_rate = S.usd_thb_rate,
    T.sugar_price_usd_per_ton = S.sugar_price_usd_per_ton,
    T.sugar_price_thb_per_ton = S.sugar_price_thb_per_ton,
    T.ingested_date = S.ingested_date,
    T.source_batch_id = S.source_batch_id,
    T.updated_at = S.updated_at
WHEN NOT MATCHED THEN
  INSERT (
    trade_date,
    commodity_ticker,
    close_price_cents_lb,
    usd_thb_rate,
    sugar_price_usd_per_ton,
    sugar_price_thb_per_ton,
    ingested_date,
    source_batch_id,
    updated_at
  )
  VALUES (
    S.trade_date,
    S.commodity_ticker,
    S.close_price_cents_lb,
    S.usd_thb_rate,
    S.sugar_price_usd_per_ton,
    S.sugar_price_thb_per_ton,
    S.ingested_date,
    S.source_batch_id,
    S.updated_at
  );
