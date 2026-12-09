"""Hybrid market data fetcher (Yahoo Finance live data + synthetic fallback).

Fetches daily closing prices for ICE Sugar No. 11 (SB=F, cents/lb) and
USD/THB exchange rate (THB=X) via yfinance, with automatic deterministic
fallback to synthetic weekday quotes if live fetching fails or is disabled.
"""

from __future__ import annotations

import logging
from datetime import date, timedelta
from typing import Callable, Final

import pandas as pd

from ingestion.generate_synthetic_data import (
    COMMODITY_TICKER,
    DEFAULT_SEED,
    MARKET_QUOTES_COLUMNS,
    generate_market_quotes,
)

logger = logging.getLogger(__name__)

FX_TICKER: Final[str] = "THB=X"
FX_LOOKBACK_BUFFER_DAYS: Final[int] = 7

HistoryFetcher = Callable[[str, date, date], pd.DataFrame]


def _default_yfinance_fetcher(ticker: str, start_date: date, end_date: date) -> pd.DataFrame:
    """Fetch daily OHLCV history from Yahoo Finance for a single ticker."""
    import yfinance as yf

    # yfinance end parameter is exclusive, so add 1 day to include end_date.
    history = yf.Ticker(ticker).history(
        start=start_date.isoformat(),
        end=(end_date + timedelta(days=1)).isoformat(),
        interval="1d",
        auto_adjust=False,
    )
    return history


def normalize_close_series(history_df: pd.DataFrame) -> pd.Series:
    """Extract a clean, date-indexed positive Close price series from OHLCV data."""
    if history_df is None or history_df.empty:
        return pd.Series(dtype="float64")

    if isinstance(history_df.columns, pd.MultiIndex):
        if "Close" not in history_df.columns.get_level_values(0):
            raise ValueError("Missing 'Close' column in MultiIndex market DataFrame.")
        close_obj = history_df["Close"]
        close_series = close_obj.iloc[:, 0] if isinstance(close_obj, pd.DataFrame) else close_obj
    else:
        if "Close" not in history_df.columns:
            raise ValueError("Missing 'Close' column in market DataFrame.")
        close_series = history_df["Close"]

    clean = pd.to_numeric(close_series, errors="coerce").dropna()
    clean = clean[clean > 0]
    if clean.empty:
        return pd.Series(dtype="float64")

    dates = pd.to_datetime(clean.index).date
    result = pd.Series(clean.to_numpy(dtype="float64"), index=dates)
    # Deduplicate by keeping the latest quote per calendar date and sort ascending.
    result = result.groupby(level=0).last().sort_index()
    return result


def build_market_quotes_from_series(
    sugar_close: pd.Series,
    fx_close: pd.Series,
    start_date: date,
    end_date: date,
    ingested_date: date,
    commodity_ticker: str = COMMODITY_TICKER,
    source_batch_id: str | None = None,
) -> pd.DataFrame:
    """Align sugar futures and USD/THB series into the staging market quotes schema."""
    if sugar_close.empty:
        raise ValueError("Sugar futures close series is empty.")
    if fx_close.empty:
        raise ValueError("USD/THB FX close series is empty.")

    # Align FX onto the union of dates and forward/back-fill so US market days
    # always receive the latest available FX quote without dropping trading days.
    union_dates = sorted(set(sugar_close.index) | set(fx_close.index))
    aligned_fx = fx_close.reindex(union_dates).ffill().bfill()

    valid_trade_dates = [
        d
        for d in sugar_close.index
        if start_date <= d <= end_date and d.weekday() < 5
    ]
    if not valid_trade_dates:
        raise ValueError(
            f"No weekday market quotes available between {start_date} and {end_date}."
        )

    batch_id = source_batch_id or f"batch_{ingested_date.strftime('%Y%m%d')}_yfinance"
    df = pd.DataFrame(
        {
            "trade_date": valid_trade_dates,
            "commodity_ticker": [commodity_ticker] * len(valid_trade_dates),
            "close_price_cents_lb": [
                round(float(sugar_close.loc[d]), 4) for d in valid_trade_dates
            ],
            "usd_thb_rate": [
                round(float(aligned_fx.loc[d]), 4) for d in valid_trade_dates
            ],
            "ingested_date": [ingested_date] * len(valid_trade_dates),
            "source_batch_id": [batch_id] * len(valid_trade_dates),
        },
        columns=list(MARKET_QUOTES_COLUMNS),
    )

    if df.isna().any().any():
        raise ValueError("Aligned market quotes DataFrame contains NaN values.")
    if (df["close_price_cents_lb"] <= 0).any() or (df["usd_thb_rate"] <= 0).any():
        raise ValueError("Market quotes contain non-positive prices or FX rates.")

    return df


def fetch_yfinance_market_quotes(
    days: int = 30,
    end_date: date | None = None,
    commodity_ticker: str = COMMODITY_TICKER,
    fx_ticker: str = FX_TICKER,
    fetcher: HistoryFetcher | None = None,
) -> pd.DataFrame:
    """Fetch and align live SB=F and USD/THB quotes from Yahoo Finance."""
    if days <= 0:
        raise ValueError("days must be a positive integer.")

    ingested_date = end_date or date.today()
    start_date = ingested_date - timedelta(days=days - 1)
    fetch_start = start_date - timedelta(days=FX_LOOKBACK_BUFFER_DAYS)
    fetch_fn = fetcher or _default_yfinance_fetcher

    sugar_raw = fetch_fn(commodity_ticker, fetch_start, ingested_date)
    fx_raw = fetch_fn(fx_ticker, fetch_start, ingested_date)

    sugar_close = normalize_close_series(sugar_raw)
    fx_close = normalize_close_series(fx_raw)

    return build_market_quotes_from_series(
        sugar_close=sugar_close,
        fx_close=fx_close,
        start_date=start_date,
        end_date=ingested_date,
        ingested_date=ingested_date,
        commodity_ticker=commodity_ticker,
    )


def fetch_market_quotes_hybrid(
    days: int = 30,
    end_date: date | None = None,
    seed: int = DEFAULT_SEED,
    commodity_ticker: str = COMMODITY_TICKER,
    fx_ticker: str = FX_TICKER,
    prefer_live: bool = True,
    fetcher: HistoryFetcher | None = None,
) -> tuple[pd.DataFrame, str]:
    """Fetch live market quotes with deterministic synthetic fallback.

    Returns:
        A tuple of (market_quotes_df, source_label) where source_label is one of:
        'yfinance', 'synthetic_fallback', or 'synthetic'.
    """
    if not prefer_live:
        df = generate_market_quotes(
            days=days,
            end_date=end_date,
            seed=seed,
            commodity_ticker=commodity_ticker,
        )
        return df, "synthetic"

    try:
        df = fetch_yfinance_market_quotes(
            days=days,
            end_date=end_date,
            commodity_ticker=commodity_ticker,
            fx_ticker=fx_ticker,
            fetcher=fetcher,
        )
        logger.info(
            "Fetched %d live market quotes (%s & %s) via yfinance.",
            len(df),
            commodity_ticker,
            fx_ticker,
        )
        return df, "yfinance"
    except Exception as exc:
        logger.warning(
            "Live market fetch failed (%s). Falling back to synthetic market quotes.",
            exc,
        )
        df = generate_market_quotes(
            days=days,
            end_date=end_date,
            seed=seed,
            commodity_ticker=commodity_ticker,
        )
        return df, "synthetic_fallback"
