"""Unit tests for the hybrid yfinance + synthetic fallback market data fetcher."""

from __future__ import annotations

from datetime import date

import pandas as pd
import pytest

from ingestion.generate_synthetic_data import MARKET_QUOTES_COLUMNS
from ingestion.market_data import (
    FX_TICKER,
    build_market_quotes_from_series,
    fetch_market_quotes_hybrid,
    normalize_close_series,
)


def _make_ohlcv(dates: list[str], closes: list[float], multi_index: bool = False) -> pd.DataFrame:
    """Build a minimal OHLCV DataFrame mimicking yfinance output."""
    index = pd.to_datetime(dates)
    if multi_index:
        columns = pd.MultiIndex.from_tuples([("Close", "SB=F"), ("Volume", "SB=F")])
        return pd.DataFrame({"Close": closes, "Volume": [100] * len(dates)}.values, index=index, columns=columns)
    return pd.DataFrame({"Close": closes, "Volume": [100] * len(dates)}, index=index)


def test_normalize_close_series_handles_single_and_multiindex() -> None:
    """Verify Close extraction, positive filtering, and date indexing."""
    single_df = _make_ohlcv(["2026-12-01", "2026-12-02", "2026-12-03"], [19.5, -1.0, float("nan")])
    single_series = normalize_close_series(single_df)
    assert list(single_series.index) == [date(2026, 12, 1)]
    assert single_series.iloc[0] == pytest.approx(19.5)

    multi_df = pd.DataFrame(
        [[20.25, 1000], [20.50, 1200]],
        index=pd.to_datetime(["2026-12-01", "2026-12-02"]),
        columns=pd.MultiIndex.from_tuples([("Close", "SB=F"), ("Volume", "SB=F")]),
    )
    multi_series = normalize_close_series(multi_df)
    assert list(multi_series.index) == [date(2026, 12, 1), date(2026, 12, 2)]
    assert multi_series.iloc[1] == pytest.approx(20.50)

    assert normalize_close_series(pd.DataFrame()).empty


def test_build_market_quotes_aligns_fx_and_filters_weekends() -> None:
    """Verify FX forward-fill alignment and weekend exclusion."""
    sugar_close = pd.Series(
        [19.1, 19.2, 19.3],
        index=[date(2026, 12, 4), date(2026, 12, 5), date(2026, 12, 7)],  # Fri, Sat, Mon
    )
    fx_close = pd.Series(
        [34.5],
        index=[date(2026, 12, 4)],  # Only Fri FX available; Mon should forward-fill
    )

    df = build_market_quotes_from_series(
        sugar_close=sugar_close,
        fx_close=fx_close,
        start_date=date(2026, 12, 1),
        end_date=date(2026, 12, 7),
        ingested_date=date(2026, 12, 7),
    )

    assert tuple(df.columns) == MARKET_QUOTES_COLUMNS
    # Saturday (2026-12-05) must be excluded
    assert list(df["trade_date"]) == [date(2026, 12, 4), date(2026, 12, 7)]
    assert list(df["usd_thb_rate"]) == [34.5, 34.5]
    assert df["source_batch_id"].iloc[0] == "batch_20261207_yfinance"


def test_fetch_market_quotes_hybrid_uses_live_when_available() -> None:
    """Verify hybrid fetcher returns live yfinance quotes when fetcher succeeds."""

    def mock_fetcher(ticker: str, start: date, end: date) -> pd.DataFrame:
        if ticker == "SB=F":
            return _make_ohlcv(["2026-12-01", "2026-12-02"], [19.8, 20.1])
        if ticker == FX_TICKER:
            return _make_ohlcv(["2026-12-01", "2026-12-02"], [34.1, 34.25])
        raise ValueError(f"Unexpected ticker: {ticker}")

    df, source = fetch_market_quotes_hybrid(
        days=7,
        end_date=date(2026, 12, 3),
        prefer_live=True,
        fetcher=mock_fetcher,
    )

    assert source == "yfinance"
    assert len(df) == 2
    assert list(df["close_price_cents_lb"]) == [19.8, 20.1]
    assert list(df["usd_thb_rate"]) == [34.1, 34.25]


def test_fetch_market_quotes_hybrid_falls_back_on_error() -> None:
    """Verify hybrid fetcher falls back to synthetic quotes when live fetch fails."""

    def failing_fetcher(ticker: str, start: date, end: date) -> pd.DataFrame:
        raise RuntimeError("Simulated Yahoo Finance timeout")

    df, source = fetch_market_quotes_hybrid(
        days=14,
        end_date=date(2026, 12, 3),
        seed=42,
        prefer_live=True,
        fetcher=failing_fetcher,
    )

    assert source == "synthetic_fallback"
    assert tuple(df.columns) == MARKET_QUOTES_COLUMNS
    assert len(df) > 0
    assert (df["close_price_cents_lb"] > 0).all()
    assert (df["usd_thb_rate"] > 0).all()


def test_fetch_market_quotes_hybrid_synthetic_mode_skips_live() -> None:
    """Verify prefer_live=False bypasses live fetcher and returns synthetic quotes."""

    def should_not_be_called(ticker: str, start: date, end: date) -> pd.DataFrame:
        raise AssertionError("Live fetcher should not be called when prefer_live=False")

    df, source = fetch_market_quotes_hybrid(
        days=10,
        end_date=date(2026, 12, 3),
        seed=42,
        prefer_live=False,
        fetcher=should_not_be_called,
    )

    assert source == "synthetic"
    assert tuple(df.columns) == MARKET_QUOTES_COLUMNS
    assert len(df) > 0
