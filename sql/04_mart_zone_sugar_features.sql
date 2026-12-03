-- ============================================================================
-- 04_mart_zone_sugar_features.sql
-- Idempotent, partition-pruned MERGE building mart_sugar_ag.mart_zone_sugar_features_daily.
-- Features:
--   - Daily zone aggregations with volume-weighted CCS% and trash impurity%
--   - Weekend/holiday forward-filled SB=F sugar price in THB/ton
--   - Calendar-aware 7-day and 14-day rolling windows via UNIX_DATE RANGE BETWEEN
-- ============================================================================

DECLARE run_start_date DATE DEFAULT DATE_SUB(CURRENT_DATE(), INTERVAL 35 DAY);
DECLARE run_end_date DATE DEFAULT CURRENT_DATE();
DECLARE lookback_start_date DATE DEFAULT DATE_SUB(run_start_date, INTERVAL 21 DAY);

MERGE INTO `mart_sugar_ag.mart_zone_sugar_features_daily` AS T
USING (
  WITH calendar_dates AS (
    SELECT cal_date
    FROM UNNEST(GENERATE_DATE_ARRAY(lookback_start_date, run_end_date)) AS cal_date
  ),
  market_quotes_window AS (
    SELECT
      trade_date,
      sugar_price_thb_per_ton
    FROM `core_sugar_ag.fact_market_quotes`
    WHERE trade_date BETWEEN lookback_start_date AND run_end_date
      AND commodity_ticker = 'SB=F'
  ),
  market_forward_filled AS (
    SELECT
      c.cal_date,
      LAST_VALUE(m.sugar_price_thb_per_ton IGNORE NULLS) OVER (
        ORDER BY c.cal_date
        ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW
      ) AS spot_sugar_thb_per_ton
    FROM calendar_dates AS c
    LEFT JOIN market_quotes_window AS m
      ON c.cal_date = m.trade_date
  ),
  daily_zone_agg AS (
    SELECT
      delivery_date AS feature_date,
      zone_id,
      COUNT(1) AS delivery_loads,
      SUM(cane_weight_tons) AS total_gross_cane_tons,
      SUM(recoverable_sugar_tons) AS total_recoverable_sugar_tons,
      SAFE_DIVIDE(
        SUM(trash_impurity_pct * cane_weight_tons),
        SUM(cane_weight_tons)
      ) AS weighted_avg_impurity_pct,
      SAFE_DIVIDE(
        SUM(ccs_pct * cane_weight_tons),
        SUM(cane_weight_tons)
      ) AS weighted_avg_ccs_pct,
      SAFE_DIVIDE(
        COUNTIF(harvest_method = 'BURNT'),
        COUNT(1)
      ) AS burnt_cane_ratio
    FROM `core_sugar_ag.fact_cane_deliveries`
    WHERE delivery_date BETWEEN lookback_start_date AND run_end_date
    GROUP BY delivery_date, zone_id
  ),
  joined_with_market AS (
    SELECT
      d.feature_date,
      d.zone_id,
      d.delivery_loads,
      d.total_gross_cane_tons,
      d.total_recoverable_sugar_tons,
      d.weighted_avg_impurity_pct,
      d.weighted_avg_ccs_pct,
      d.burnt_cane_ratio,
      m.spot_sugar_thb_per_ton
    FROM daily_zone_agg AS d
    LEFT JOIN market_forward_filled AS m
      ON d.feature_date = m.cal_date
  ),
  rolling_features AS (
    SELECT
      feature_date,
      zone_id,
      delivery_loads,
      total_gross_cane_tons,
      total_recoverable_sugar_tons,
      weighted_avg_impurity_pct,
      weighted_avg_ccs_pct,
      burnt_cane_ratio,
      spot_sugar_thb_per_ton,
      AVG(weighted_avg_impurity_pct) OVER (
        PARTITION BY zone_id
        ORDER BY UNIX_DATE(feature_date)
        RANGE BETWEEN 6 PRECEDING AND CURRENT ROW
      ) AS rolling_7d_impurity_pct,
      AVG(spot_sugar_thb_per_ton) OVER (
        PARTITION BY zone_id
        ORDER BY UNIX_DATE(feature_date)
        RANGE BETWEEN 13 PRECEDING AND CURRENT ROW
      ) AS rolling_14d_sugar_price_thb,
      total_recoverable_sugar_tons * spot_sugar_thb_per_ton AS simulated_gross_sugar_value_thb,
      CURRENT_TIMESTAMP() AS updated_at
    FROM joined_with_market
  )
  SELECT
    feature_date,
    zone_id,
    delivery_loads,
    total_gross_cane_tons,
    total_recoverable_sugar_tons,
    weighted_avg_impurity_pct,
    weighted_avg_ccs_pct,
    burnt_cane_ratio,
    spot_sugar_thb_per_ton,
    rolling_7d_impurity_pct,
    rolling_14d_sugar_price_thb,
    simulated_gross_sugar_value_thb,
    updated_at
  FROM rolling_features
  WHERE feature_date BETWEEN run_start_date AND run_end_date
) AS S
ON T.feature_date = S.feature_date
  AND T.zone_id = S.zone_id
  AND T.feature_date BETWEEN run_start_date AND run_end_date
WHEN MATCHED THEN
  UPDATE SET
    T.delivery_loads = S.delivery_loads,
    T.total_gross_cane_tons = S.total_gross_cane_tons,
    T.total_recoverable_sugar_tons = S.total_recoverable_sugar_tons,
    T.weighted_avg_impurity_pct = S.weighted_avg_impurity_pct,
    T.weighted_avg_ccs_pct = S.weighted_avg_ccs_pct,
    T.burnt_cane_ratio = S.burnt_cane_ratio,
    T.spot_sugar_thb_per_ton = S.spot_sugar_thb_per_ton,
    T.rolling_7d_impurity_pct = S.rolling_7d_impurity_pct,
    T.rolling_14d_sugar_price_thb = S.rolling_14d_sugar_price_thb,
    T.simulated_gross_sugar_value_thb = S.simulated_gross_sugar_value_thb,
    T.updated_at = S.updated_at
WHEN NOT MATCHED THEN
  INSERT (
    feature_date,
    zone_id,
    delivery_loads,
    total_gross_cane_tons,
    total_recoverable_sugar_tons,
    weighted_avg_impurity_pct,
    weighted_avg_ccs_pct,
    burnt_cane_ratio,
    spot_sugar_thb_per_ton,
    rolling_7d_impurity_pct,
    rolling_14d_sugar_price_thb,
    simulated_gross_sugar_value_thb,
    updated_at
  )
  VALUES (
    S.feature_date,
    S.zone_id,
    S.delivery_loads,
    S.total_gross_cane_tons,
    S.total_recoverable_sugar_tons,
    S.weighted_avg_impurity_pct,
    S.weighted_avg_ccs_pct,
    S.burnt_cane_ratio,
    S.spot_sugar_thb_per_ton,
    S.rolling_7d_impurity_pct,
    S.rolling_14d_sugar_price_thb,
    S.simulated_gross_sugar_value_thb,
    S.updated_at
  );
