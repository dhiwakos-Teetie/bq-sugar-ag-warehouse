"""Idempotent BigQuery Staging loader with offline local preview support.

Usage:
    # Offline preview (no GCP credentials required):
    python -m ingestion.load_to_bq --days 30 --dry-run-local

    # Load directly into BigQuery staging tables (free batch load):
    python -m ingestion.load_to_bq --days 30
"""

from __future__ import annotations

import argparse
import logging
from datetime import date
from pathlib import Path
from typing import Sequence

import pandas as pd

from ingestion.config import WarehouseConfig, load_config
from ingestion.generate_synthetic_data import (
    DEFAULT_SEED,
    generate_cane_deliveries,
)
from ingestion.market_data import fetch_market_quotes_hybrid

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s",
)
logger = logging.getLogger(__name__)

STAGING_PARTITION_EXPIRATION_MS = 90 * 24 * 60 * 60 * 1000


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    """Parse CLI arguments for the staging ingestion runner."""
    parser = argparse.ArgumentParser(
        description="Generate synthetic Sugar & Ag datasets and load to BigQuery Staging."
    )
    parser.add_argument(
        "--days",
        type=int,
        default=30,
        help="Number of trailing days of data to generate (default: 30).",
    )
    parser.add_argument(
        "--loads-per-day",
        type=int,
        default=120,
        help="Number of cane delivery truckloads per day (default: 120).",
    )
    parser.add_argument(
        "--seed",
        type=int,
        default=DEFAULT_SEED,
        help=f"Random seed for deterministic generation (default: {DEFAULT_SEED}).",
    )
    parser.add_argument(
        "--end-date",
        type=date.fromisoformat,
        default=None,
        help="Optional end date in YYYY-MM-DD format (default: today).",
    )
    parser.add_argument(
        "--dry-run-local",
        action="store_true",
        help="Export local Parquet/CSV previews into data_preview/ without connecting to GCP.",
    )
    parser.add_argument(
        "--market-source",
        choices=("hybrid", "synthetic"),
        default="hybrid",
        help="Market quotes source: 'hybrid' (live yfinance + synthetic fallback) or 'synthetic' (default: hybrid).",
    )
    return parser.parse_args(argv)


def export_local_preview(
    deliveries_df: pd.DataFrame,
    market_df: pd.DataFrame,
    preview_dir: Path,
) -> tuple[Path, Path]:
    """Write Parquet and CSV previews locally for offline verification."""
    preview_dir.mkdir(parents=True, exist_ok=True)

    deliveries_parquet = preview_dir / "stg_cane_deliveries.parquet"
    deliveries_csv = preview_dir / "stg_cane_deliveries.csv"
    market_parquet = preview_dir / "stg_market_quotes.parquet"
    market_csv = preview_dir / "stg_market_quotes.csv"

    deliveries_df.to_parquet(deliveries_parquet, index=False)
    deliveries_df.to_csv(deliveries_csv, index=False)
    market_df.to_parquet(market_parquet, index=False)
    market_df.to_csv(market_csv, index=False)

    logger.info(
        "Exported local previews to %s (%d deliveries, %d market quotes).",
        preview_dir.resolve(),
        len(deliveries_df),
        len(market_df),
    )
    return deliveries_parquet, market_parquet


def load_dataframe_to_bigquery(
    df: pd.DataFrame,
    table_id: str,
    config: WarehouseConfig,
    schema: list[object],
) -> int:
    """Batch-load a DataFrame into a partitioned BigQuery staging table."""
    from google.cloud import bigquery

    client = bigquery.Client(project=config.project_id, location=config.location)

    job_config = bigquery.LoadJobConfig(
        schema=schema,
        write_disposition=bigquery.WriteDisposition.WRITE_APPEND,
        create_disposition=bigquery.CreateDisposition.CREATE_IF_NEEDED,
        time_partitioning=bigquery.TimePartitioning(
            type_=bigquery.TimePartitioningType.DAY,
            field="ingested_date",
            expiration_ms=STAGING_PARTITION_EXPIRATION_MS,
        ),
    )

    load_job = client.load_table_from_dataframe(
        df,
        destination=table_id,
        job_config=job_config,
        location=config.location,
    )
    load_job.result()

    logger.info("Loaded %d rows into %s (WRITE_APPEND).", len(df), table_id)
    return len(df)


def _build_bigquery_schemas() -> tuple[list[object], list[object]]:
    """Build explicit BigQuery SchemaField lists for both staging tables."""
    from google.cloud import bigquery

    deliveries_schema = [
        bigquery.SchemaField("ticket_id", "STRING", mode="REQUIRED"),
        bigquery.SchemaField("delivery_date", "DATE", mode="REQUIRED"),
        bigquery.SchemaField("zone_id", "STRING", mode="REQUIRED"),
        bigquery.SchemaField("harvest_method", "STRING", mode="REQUIRED"),
        bigquery.SchemaField("cane_weight_tons", "FLOAT64", mode="REQUIRED"),
        bigquery.SchemaField("ccs_pct", "FLOAT64", mode="REQUIRED"),
        bigquery.SchemaField("trash_impurity_pct", "FLOAT64", mode="REQUIRED"),
        bigquery.SchemaField("ingested_date", "DATE", mode="REQUIRED"),
        bigquery.SchemaField("source_batch_id", "STRING", mode="REQUIRED"),
    ]

    market_schema = [
        bigquery.SchemaField("trade_date", "DATE", mode="REQUIRED"),
        bigquery.SchemaField("commodity_ticker", "STRING", mode="REQUIRED"),
        bigquery.SchemaField("close_price_cents_lb", "FLOAT64", mode="REQUIRED"),
        bigquery.SchemaField("usd_thb_rate", "FLOAT64", mode="REQUIRED"),
        bigquery.SchemaField("ingested_date", "DATE", mode="REQUIRED"),
        bigquery.SchemaField("source_batch_id", "STRING", mode="REQUIRED"),
    ]
    return deliveries_schema, market_schema


def main(argv: Sequence[str] | None = None) -> int:
    """Entry point for synthetic data generation and staging load."""
    args = parse_args(argv)
    config = load_config(require_project_id=not args.dry_run_local)

    deliveries_df = generate_cane_deliveries(
        days=args.days,
        loads_per_day=args.loads_per_day,
        end_date=args.end_date,
        seed=args.seed,
    )
    market_df, market_source = fetch_market_quotes_hybrid(
        days=args.days,
        end_date=args.end_date,
        seed=args.seed,
        prefer_live=args.market_source == "hybrid",
    )
    logger.info("Market quotes source selected: %s (%d rows).", market_source, len(market_df))

    if args.dry_run_local:
        export_local_preview(deliveries_df, market_df, config.preview_dir)
        return 0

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
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
