-- ============================================================================
-- 06_bqml_advanced_models.sql
-- Multi-Zone BigQuery ML (BQML) Time-Series Forecasting with ARIMA_PLUS.
-- Complements the LINEAR_REG yield model (05_bqml_sugar_yield_model.sql) by
-- forecasting 7-day daily CCS% trajectories per harvesting zone.
-- ============================================================================

CREATE OR REPLACE MODEL `mart_sugar_ag.bqml_ccs_arima_plus`
OPTIONS (
  model_type = 'ARIMA_PLUS',
  time_series_timestamp_col = 'feature_date',
  time_series_data_col = 'weighted_avg_ccs_pct',
  time_series_id_col = 'zone_id',
  horizon = 7,
  auto_arima = TRUE,
  data_frequency = 'DAILY'
) AS
SELECT
  feature_date,
  zone_id,
  weighted_avg_ccs_pct
FROM `mart_sugar_ag.mart_zone_sugar_features_daily`
WHERE feature_date >= DATE_SUB(CURRENT_DATE(), INTERVAL 90 DAY)
  AND weighted_avg_ccs_pct IS NOT NULL;

-- Evaluate per-zone ARIMA(p,d,q) orders and model fit (AIC, variance)
SELECT
  zone_id,
  non_seasonal_p,
  non_seasonal_d,
  non_seasonal_q,
  ROUND(AIC, 2) AS aic,
  ROUND(variance, 4) AS variance
FROM ML.ARIMA_EVALUATE(MODEL `mart_sugar_ag.bqml_ccs_arima_plus`)
ORDER BY zone_id;

-- Generate 7-day ahead CCS% forecast with 80% prediction intervals
SELECT
  zone_id,
  DATE(forecast_timestamp) AS forecast_date,
  ROUND(forecast_value, 4) AS predicted_ccs_pct,
  ROUND(prediction_interval_lower_bound, 4) AS lower_bound_80pct,
  ROUND(prediction_interval_upper_bound, 4) AS upper_bound_80pct
FROM ML.FORECAST(
  MODEL `mart_sugar_ag.bqml_ccs_arima_plus`,
  STRUCT(7 AS horizon, 0.8 AS confidence_level)
)
ORDER BY zone_id, forecast_date;
