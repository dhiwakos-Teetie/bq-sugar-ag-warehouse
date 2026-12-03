-- ============================================================================
-- 02_merge_core_deliveries.sql
-- Idempotent, partition-pruned MERGE from stg_sugar_ag.stg_cane_deliveries
-- into core_sugar_ag.fact_cane_deliveries.
-- ============================================================================

DECLARE run_start_date DATE DEFAULT DATE_SUB(CURRENT_DATE(), INTERVAL 35 DAY);
DECLARE run_end_date DATE DEFAULT CURRENT_DATE();

MERGE INTO `core_sugar_ag.fact_cane_deliveries` AS T
USING (
  WITH deduplicated_staging AS (
    SELECT
      ticket_id,
      delivery_date,
      zone_id,
      harvest_method,
      cane_weight_tons,
      ccs_pct,
      trash_impurity_pct,
      ingested_date,
      source_batch_id
    FROM `stg_sugar_ag.stg_cane_deliveries`
    WHERE delivery_date BETWEEN run_start_date AND run_end_date
    QUALIFY ROW_NUMBER() OVER (
      PARTITION BY ticket_id
      ORDER BY ingested_date DESC, source_batch_id DESC
    ) = 1
  ),
  enriched_deliveries AS (
    SELECT
      ticket_id,
      delivery_date,
      zone_id,
      harvest_method,
      cane_weight_tons,
      ccs_pct,
      trash_impurity_pct,
      cane_weight_tons * (1.0 - SAFE_DIVIDE(trash_impurity_pct, 100.0)) AS net_clean_cane_tons,
      (
        cane_weight_tons * (1.0 - SAFE_DIVIDE(trash_impurity_pct, 100.0))
      ) * SAFE_DIVIDE(ccs_pct, 100.0) AS recoverable_sugar_tons,
      ingested_date,
      source_batch_id,
      CURRENT_TIMESTAMP() AS updated_at
    FROM deduplicated_staging
  )
  SELECT
    ticket_id,
    delivery_date,
    zone_id,
    harvest_method,
    cane_weight_tons,
    ccs_pct,
    trash_impurity_pct,
    net_clean_cane_tons,
    recoverable_sugar_tons,
    ingested_date,
    source_batch_id,
    updated_at
  FROM enriched_deliveries
) AS S
ON T.ticket_id = S.ticket_id
  AND T.delivery_date BETWEEN run_start_date AND run_end_date
WHEN MATCHED THEN
  UPDATE SET
    T.delivery_date = S.delivery_date,
    T.zone_id = S.zone_id,
    T.harvest_method = S.harvest_method,
    T.cane_weight_tons = S.cane_weight_tons,
    T.ccs_pct = S.ccs_pct,
    T.trash_impurity_pct = S.trash_impurity_pct,
    T.net_clean_cane_tons = S.net_clean_cane_tons,
    T.recoverable_sugar_tons = S.recoverable_sugar_tons,
    T.ingested_date = S.ingested_date,
    T.source_batch_id = S.source_batch_id,
    T.updated_at = S.updated_at
WHEN NOT MATCHED THEN
  INSERT (
    ticket_id,
    delivery_date,
    zone_id,
    harvest_method,
    cane_weight_tons,
    ccs_pct,
    trash_impurity_pct,
    net_clean_cane_tons,
    recoverable_sugar_tons,
    ingested_date,
    source_batch_id,
    updated_at
  )
  VALUES (
    S.ticket_id,
    S.delivery_date,
    S.zone_id,
    S.harvest_method,
    S.cane_weight_tons,
    S.ccs_pct,
    S.trash_impurity_pct,
    S.net_clean_cane_tons,
    S.recoverable_sugar_tons,
    S.ingested_date,
    S.source_batch_id,
    S.updated_at
  );
