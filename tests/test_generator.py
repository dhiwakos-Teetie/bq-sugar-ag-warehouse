"""Unit tests for the deterministic synthetic data generator."""

from __future__ import annotations

from datetime import date

import pandas as pd
import pytest

from ingestion.generate_synthetic_data import (
    CANE_DELIVERIES_COLUMNS,
    DEFAULT_ZONES,
    HARVEST_METHODS,
    MARKET_QUOTES_COLUMNS,
    generate_cane_deliveries,
    generate_market_quotes,
)


def test_cane_deliveries_schema_and_row_count() -> None:
    """Verify expected columns, uniqueness of ticket_id, and exact row count."""
    fixed_end = date(2026, 12, 1)
    df = generate_cane_deliveries(days=10, loads_per_day=50, end_date=fixed_end, seed=42)

    assert tuple(df.columns) == CANE_DELIVERIES_COLUMNS
    assert len(df) == 500
    assert df["ticket_id"].is_unique
    assert df.isna().sum().sum() == 0
    assert set(df["zone_id"].unique()).issubset(set(DEFAULT_ZONES))
    assert set(df["harvest_method"].unique()).issubset(set(HARVEST_METHODS))


def test_cane_deliveries_value_bounds() -> None:
    """Verify physical and percentage bounds on synthetic cane deliveries."""
    df = generate_cane_deliveries(days=20, loads_per_day=100, end_date=date(2026, 12, 1))

    assert (df["cane_weight_tons"] >= 10.0).all()
    assert (df["cane_weight_tons"] <= 45.0).all()
    assert (df["trash_impurity_pct"] >= 0.5).all()
    assert (df["trash_impurity_pct"] <= 25.0).all()
    assert (df["ccs_pct"] >= 6.0).all()
    assert (df["ccs_pct"] <= 17.0).all()


def test_cane_deliveries_domain_correlations() -> None:
    """Verify BURNT cane has higher trash impurity and trash negatively correlates with CCS%."""
    df = generate_cane_deliveries(days=30, loads_per_day=150, end_date=date(2026, 12, 1), seed=42)

    burnt_mean_trash = df.loc[df["harvest_method"] == "BURNT", "trash_impurity_pct"].mean()
    fresh_mean_trash = df.loc[df["harvest_method"] == "FRESH_CUT", "trash_impurity_pct"].mean()

    assert burnt_mean_trash > fresh_mean_trash + 3.0
    assert 7.5 <= burnt_mean_trash <= 10.0
    assert 3.2 <= fresh_mean_trash <= 5.2

    burnt_ratio = (df["harvest_method"] == "BURNT").mean()
    assert 0.20 <= burnt_ratio <= 0.30

    corr_trash_ccs = df["trash_impurity_pct"].corr(df["ccs_pct"])
    assert corr_trash_ccs < -0.35


def test_cane_deliveries_determinism() -> None:
    """Verify same seed and end_date produce identical DataFrames."""
    fixed_end = date(2026, 12, 1)
    df1 = generate_cane_deliveries(days=7, loads_per_day=30, end_date=fixed_end, seed=42)
    df2 = generate_cane_deliveries(days=7, loads_per_day=30, end_date=fixed_end, seed=42)

    pd.testing.assert_frame_equal(df1, df2)


def test_market_quotes_schema_weekdays_and_bounds() -> None:
    """Verify market quotes only contain weekdays and remain within realistic bounds."""
    fixed_end = date(2026, 12, 1)
    df = generate_market_quotes(days=30, end_date=fixed_end, seed=42)

    assert tuple(df.columns) == MARKET_QUOTES_COLUMNS
    assert len(df) > 0
    assert df["trade_date"].is_unique
    assert df.isna().sum().sum() == 0

    # Ensure no Saturday (5) or Sunday (6) rows exist
    weekdays = [d.weekday() for d in df["trade_date"]]
    assert all(day < 5 for day in weekdays)

    assert (df["close_price_cents_lb"] >= 12.0).all()
    assert (df["close_price_cents_lb"] <= 32.0).all()
    assert (df["usd_thb_rate"] >= 30.0).all()
    assert (df["usd_thb_rate"] <= 40.0).all()
    assert (df["commodity_ticker"] == "SB=F").all()


def test_invalid_inputs_raise_value_error() -> None:
    """Verify invalid parameters raise clear ValueError exceptions."""
    with pytest.raises(ValueError):
        generate_cane_deliveries(days=0)
    with pytest.raises(ValueError):
        generate_cane_deliveries(loads_per_day=-5)
    with pytest.raises(ValueError):
        generate_cane_deliveries(zones=())
    with pytest.raises(ValueError):
        generate_market_quotes(days=0)
