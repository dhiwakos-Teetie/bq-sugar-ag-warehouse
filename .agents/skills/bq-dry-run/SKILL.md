---
name: bq-dry-run
description: "Validate BigQuery SQL syntax and estimate bytes scanned using bq CLI --dry_run before executing queries."
---

# BigQuery Dry-Run Cost & Syntax Check

When asked to verify BigQuery SQL files or estimate query scan cost:

1. Check if `bq` CLI is installed and authenticated (`bq version`).
2. For each `.sql` file in `sql/` and `tests/`, execute:
   ```bash
   bq query --use_legacy_sql=false --dry_run < sql/<filename>.sql
   ```
3. Inspect the estimated bytes processed:
   - Ensure `MERGE` queries do NOT trigger full-table scans when target tables are populated.
   - Report the estimated MB/GB scanned per query clearly in a summary table.
4. If `bq` CLI is not authenticated locally, validate SQL structure against `.agents/rules/bigquery-sql.md` checklist instead.