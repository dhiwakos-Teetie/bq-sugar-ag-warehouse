---
trigger: glob
globs: "**/*.sql"
description: "BigQuery cost optimization, partitioning, clustering, and idempotent MERGE standards."
---

# BigQuery SQL Engineering Rules

1. **Mandatory Partitioning & Clustering:**
   - Staging tables (`stg_sugar_ag.*`): Partition by `ingested_date` (`DATE`) with `partition_expiration_days = 90`.
   - Core Fact tables (`core_sugar_ag.fact_*`): Partition by business event date (`delivery_date` or `trade_date`), set `require_partition_filter = TRUE`, and `CLUSTER BY` high-frequency filter columns (`zone_id, harvest_method` or `commodity_ticker`).
   - Feature Mart (`mart_sugar_ag.*`): Partition by `feature_date` and `CLUSTER BY zone_id`.

2. **Partition Pruning on MERGE (Cost Control):**
   - Every `MERGE` statement MUST declare `run_start_date` and `run_end_date` parameters and include `AND T.<partition_col> BETWEEN run_start_date AND run_end_date` directly inside the `ON` clause so BigQuery prunes target partitions.

3. **Deduplication & Safe Arithmetic:**
   - Deduplicate staging sources inside CTEs or `USING` subqueries via `QUALIFY ROW_NUMBER() OVER (PARTITION BY <natural_key> ORDER BY ingested_date DESC) = 1`.
   - Always use `SAFE_DIVIDE(numerator, denominator)` for ratios and weighted averages to prevent division-by-zero failures.

4. **Time-Series Feature Engineering:**
   - Forward-fill non-trading weekend/holiday market quotes across generated calendar dates using `LAST_VALUE(price IGNORE NULLS) OVER (ORDER BY cal_date ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW)`.
   - Compute rolling windows over sparse dates using `ORDER BY UNIX_DATE(feature_date) RANGE BETWEEN <N> PRECEDING AND CURRENT ROW` rather than `ROWS BETWEEN`.