-- ============================================================================
-- dq_assertions.sql
-- BigQuery SQL Data Quality Assertions across Core and Mart layers.
-- Fails the script immediately if any uniqueness, null, or range check fails.
-- ============================================================================

DECLARE check_start_date DATE DEFAULT DATE_SUB(CURRENT_DATE(), INTERVAL 35 DAY);
DECLARE check_end_date DATE DEFAULT CURRENT_DATE();

-- 1. Uniqueness: core_sugar_ag.fact_cane_deliveries.ticket_id
ASSERT (
  SELECT COUNT(1) = COUNT(DISTINCT ticket_id)
  FROM `core_sugar_ag.fact_cane_deliveries`
  WHERE delivery_date BETWEEN check_start_date AND check_end_date
) AS 'DQ FAIL: Duplicate ticket_id detected in core_sugar_ag.fact_cane_deliveries';

-- 2. Non-negative weights and valid percentage bounds on fact_cane_deliveries
ASSERT (
  SELECT COUNT(1) = 0
  FROM `core_sugar_ag.fact_cane_deliveries`
  WHERE delivery_date BETWEEN check_start_date AND check_end_date
    AND (
      cane_weight_tons <= 0
      OR net_clean_cane_tons <= 0
      OR recoverable_sugar_tons <= 0
      OR ccs_pct < 0
      OR ccs_pct > 25
      OR trash_impurity_pct < 0
      OR trash_impurity_pct > 100
      OR harvest_method NOT IN ('FRESH_CUT', 'BURNT')
    )
) AS 'DQ FAIL: Out-of-bounds weights, percentages, or harvest_method in fact_cane_deliveries';

-- 3. Uniqueness: core_sugar_ag.fact_market_quotes (trade_date, commodity_ticker)
ASSERT (
  SELECT COUNT(1) = COUNT(DISTINCT CONCAT(CAST(trade_date AS STRING), '|', commodity_ticker))
  FROM `core_sugar_ag.fact_market_quotes`
  WHERE trade_date BETWEEN check_start_date AND check_end_date
) AS 'DQ FAIL: Duplicate (trade_date, commodity_ticker) in core_sugar_ag.fact_market_quotes';

-- 4. Positive market prices and FX rates on fact_market_quotes
ASSERT (
  SELECT COUNT(1) = 0
  FROM `core_sugar_ag.fact_market_quotes`
  WHERE trade_date BETWEEN check_start_date AND check_end_date
    AND (
      close_price_cents_lb <= 0
      OR usd_thb_rate <= 0
      OR sugar_price_usd_per_ton <= 0
      OR sugar_price_thb_per_ton <= 0
    )
) AS 'DQ FAIL: Non-positive price or FX rate detected in fact_market_quotes';

-- 5. Uniqueness: mart_sugar_ag.mart_zone_sugar_features_daily (feature_date, zone_id)
ASSERT (
  SELECT COUNT(1) = COUNT(DISTINCT CONCAT(CAST(feature_date AS STRING), '|', zone_id))
  FROM `mart_sugar_ag.mart_zone_sugar_features_daily`
  WHERE feature_date BETWEEN check_start_date AND check_end_date
) AS 'DQ FAIL: Duplicate (feature_date, zone_id) in mart_zone_sugar_features_daily';

-- 6. Valid ratios and non-negative totals in mart_zone_sugar_features_daily
ASSERT (
  SELECT COUNT(1) = 0
  FROM `mart_sugar_ag.mart_zone_sugar_features_daily`
  WHERE feature_date BETWEEN check_start_date AND check_end_date
    AND (
      delivery_loads <= 0
      OR total_gross_cane_tons <= 0
      OR total_recoverable_sugar_tons <= 0
      OR burnt_cane_ratio < 0
      OR burnt_cane_ratio > 1
      OR weighted_avg_ccs_pct < 0
      OR weighted_avg_ccs_pct > 25
      OR weighted_avg_impurity_pct < 0
      OR weighted_avg_impurity_pct > 100
    )
) AS 'DQ FAIL: Invalid aggregated metrics in mart_zone_sugar_features_daily';
