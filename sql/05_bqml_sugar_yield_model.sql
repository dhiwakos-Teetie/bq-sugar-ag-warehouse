-- ============================================================================
-- 05_bqml_sugar_yield_model.sql
-- BigQuery ML (BQML) Linear Regression model predicting daily zone CCS%
-- (weighted_avg_ccs_pct) from harvest quality and rolling impurity features.
-- Runs directly inside BigQuery using on-demand query quota (no VM/GPU needed).
-- ============================================================================

CREATE OR REPLACE MODEL `mart_sugar_ag.bqml_ccs_yield_predictor`
OPTIONS (
  model_type = 'LINEAR_REG',
  input_label_cols = ['weighted_avg_ccs_pct'],
  data_split_method = 'AUTO_SPLIT',
  l2_reg = 0.1
) AS
SELECT
  zone_id,
  weighted_avg_impurity_pct,
  burnt_cane_ratio,
  rolling_7d_impurity_pct,
  delivery_loads,
  weighted_avg_ccs_pct
FROM `mart_sugar_ag.mart_zone_sugar_features_daily`
WHERE feature_date >= DATE_SUB(CURRENT_DATE(), INTERVAL 90 DAY)
  AND weighted_avg_ccs_pct IS NOT NULL
  AND weighted_avg_impurity_pct IS NOT NULL
  AND rolling_7d_impurity_pct IS NOT NULL;

-- Evaluate trained model metrics (MAE, RMSE, R2)
SELECT
  ROUND(mean_absolute_error, 4) AS mae_ccs_pct,
  ROUND(SQRT(mean_squared_error), 4) AS rmse_ccs_pct,
  ROUND(r2_score, 4) AS r2_score
FROM ML.EVALUATE(MODEL `mart_sugar_ag.bqml_ccs_yield_predictor`);
