"""End-to-end BigQuery Medallion pipeline runner with dry-run cost estimation.

Usage:
    # Estimate bytes scanned for every SQL step without executing:
    python -m ingestion.run_pipeline --sql-only --dry-run

    # Run full pipeline (Generate -> Staging Load -> Core MERGE -> Mart -> DQ ASSERT):
    python -m ingestion.run_pipeline --days 30

    # Include BigQuery ML model training step:
    python -m ingestion.run_pipeline --days 30 --run-bqml
"""

from __future__ import annotations

import argparse
import logging
from pathlib import Path
from typing import Sequence

from ingestion.config import WarehouseConfig, load_config
from ingestion.generate_synthetic_data import (
    DEFAULT_SEED,
    generate_cane_deliveries,
)
from ingestion.load_to_bq import _build_bigquery_schemas, load_dataframe_to_bigquery
from ingestion.market_data import fetch_market_quotes_hybrid

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s",
)
logger = logging.getLogger(__name__)

CORE_SQL_STEPS: tuple[Path, ...] = (
    Path("sql/01_ddl_schemas_and_tables.sql"),
    Path("sql/02_merge_core_deliveries.sql"),
    Path("sql/03_merge_core_market_quotes.sql"),
    Path("sql/04_mart_zone_sugar_features.sql"),
    Path("tests/dq_assertions.sql"),
)

BQML_SQL_STEP: Path = Path("sql/05_bqml_sugar_yield_model.sql")


def build_sql_plan(
    include_ddl: bool = True,
    include_bqml: bool = False,
    repo_root: Path | None = None,
) -> list[Path]:
    """Return the ordered list of SQL files for the pipeline run."""
    root = repo_root or Path.cwd()
    steps = list(CORE_SQL_STEPS if include_ddl else CORE_SQL_STEPS[1:])
    if include_bqml:
        steps.append(BQML_SQL_STEP)
    return [root / step for step in steps]


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    """Parse CLI arguments for the end-to-end BigQuery pipeline runner."""
    parser = argparse.ArgumentParser(
        description="Run the Sugar & Ag Commodities BigQuery Medallion pipeline."
    )
    parser.add_argument(
        "--days",
        type=int,
        default=30,
        help="Number of trailing days to generate for staging load (default: 30).",
    )
    parser.add_argument(
        "--loads-per-day",
        type=int,
        default=120,
        help="Synthetic cane delivery loads per day (default: 120).",
    )
    parser.add_argument(
        "--seed",
        type=int,
        default=DEFAULT_SEED,
        help=f"Deterministic random seed (default: {DEFAULT_SEED}).",
    )
    parser.add_argument(
        "--sql-only",
        action="store_true",
        help="Skip Python staging load and execute SQL steps only.",
    )
    parser.add_argument(
        "--skip-ddl",
        action="store_true",
        help="Skip 01_ddl_schemas_and_tables.sql (useful for recurring daily runs).",
    )
    parser.add_argument(
        "--run-bqml",
        action="store_true",
        help="Also run sql/05_bqml_sugar_yield_model.sql after DQ assertions.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Validate SQL syntax and estimate bytes processed without executing.",
    )
    parser.add_argument(
        "--market-source",
        choices=("hybrid", "synthetic"),
        default="hybrid",
        help="Market quotes source: 'hybrid' (live yfinance + synthetic fallback) or 'synthetic' (default: hybrid).",
    )
    return parser.parse_args(argv)


def execute_sql_file(
    sql_path: Path,
    config: WarehouseConfig,
    dry_run: bool = False,
) -> int:
    """Execute (or dry-run) a GoogleSQL script file on BigQuery."""
    from google.cloud import bigquery

    if not sql_path.is_file():
        raise FileNotFoundError(f"SQL file not found: {sql_path}")

    sql_text = sql_path.read_text(encoding="utf-8")
    client = bigquery.Client(project=config.project_id, location=config.location)

    job_config = bigquery.QueryJobConfig(
        use_legacy_sql=False,
        dry_run=dry_run,
        use_query_cache=not dry_run,
    )
    query_job = client.query(sql_text, job_config=job_config, location=config.location)

    if dry_run:
        bytes_est = int(query_job.total_bytes_processed or 0)
        logger.info("[DRY-RUN] %s -> estimated %d bytes", sql_path.name, bytes_est)
        return bytes_est

    query_job.result()
    bytes_processed = int(query_job.total_bytes_processed or 0)
    logger.info(
        "[DONE] %s -> processed %d bytes (job_id=%s)",
        sql_path.name,
        bytes_processed,
        query_job.job_id,
    )
    return bytes_processed


def main(argv: Sequence[str] | None = None) -> int:
    """Run the full Sugar & Ag BigQuery Medallion pipeline."""
    args = parse_args(argv)
    config = load_config(require_project_id=True)

    if not args.sql_only and not args.dry_run:
        deliveries_df = generate_cane_deliveries(
            days=args.days,
            loads_per_day=args.loads_per_day,
            seed=args.seed,
        )
        market_df, market_source = fetch_market_quotes_hybrid(
            days=args.days,
            seed=args.seed,
            prefer_live=args.market_source == "hybrid",
        )
        logger.info("Market quotes source selected: %s (%d rows).", market_source, len(market_df))
        deliveries_schema, market_schema = _build_bigquery_schemas()

        load_dataframe_to_bigquery(
            deliveries_df,
            config.stg_cane_deliveries_table,
            config,
            deliveries_schema,
        )
        load_dataframe_to_bigquery(
            market_df,
            config.stg_market_quotes_table,
            config,
            market_schema,
        )

    sql_plan = build_sql_plan(
        include_ddl=not args.skip_ddl,
        include_bqml=args.run_bqml,
    )

    total_bytes = 0
    for sql_file in sql_plan:
        total_bytes += execute_sql_file(sql_file, config=config, dry_run=args.dry_run)

    logger.info(
        "Pipeline finished (%s). Total bytes across %d SQL scripts: %d bytes.",
        "DRY-RUN" if args.dry_run else "EXECUTED",
        len(sql_plan),
        total_bytes,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
