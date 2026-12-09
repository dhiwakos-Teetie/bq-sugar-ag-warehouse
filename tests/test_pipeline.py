"""Unit tests for the BigQuery pipeline orchestration plan and CLI parser."""

from __future__ import annotations

from pathlib import Path

from ingestion.run_pipeline import build_sql_plan, parse_args


def test_build_sql_plan_default() -> None:
    """Verify default SQL plan includes DDL, MERGEs, Mart, and DQ assertions."""
    plan = build_sql_plan(include_ddl=True, include_bqml=False, repo_root=Path("."))
    names = [p.name for p in plan]

    assert names == [
        "01_ddl_schemas_and_tables.sql",
        "02_merge_core_deliveries.sql",
        "03_merge_core_market_quotes.sql",
        "04_mart_zone_sugar_features.sql",
        "dq_assertions.sql",
    ]


def test_build_sql_plan_skip_ddl_and_include_bqml() -> None:
    """Verify recurring daily plan can skip DDL and append BigQuery ML training."""
    plan = build_sql_plan(include_ddl=False, include_bqml=True, repo_root=Path("."))
    names = [p.name for p in plan]

    assert names == [
        "02_merge_core_deliveries.sql",
        "03_merge_core_market_quotes.sql",
        "04_mart_zone_sugar_features.sql",
        "dq_assertions.sql",
        "05_bqml_sugar_yield_model.sql",
    ]


def test_parse_args_flags() -> None:
    """Verify CLI flags parse cleanly."""
    args = parse_args(
        ["--days", "60", "--sql-only", "--skip-ddl", "--run-bqml", "--dry-run", "--market-source", "synthetic"]
    )
    assert args.days == 60
    assert args.sql_only is True
    assert args.skip_ddl is True
    assert args.run_bqml is True
    assert args.dry_run is True
    assert args.market_source == "synthetic"
