"""Deterministic synthetic data generator for the Sugar & Ag Commodities Warehouse.

All agricultural telemetry (cane weight, CCS%, trash impurity%, zones) and
commodity market quotes are 100% synthetically generated using statistical
distributions with a fixed random seed for reproducibility.
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Final, Sequence

import numpy as np
import pandas as pd

DEFAULT_SEED: Final[int] = 42
DEFAULT_ZONES: Final[tuple[str, ...]] = (
    "ZONE_NE_01",
    "ZONE_NE_02",
    "ZONE_CENTRAL_01",
    "ZONE_CENTRAL_02",
    "ZONE_NORTH_01",
)
HARVEST_METHODS: Final[tuple[str, ...]] = ("FRESH_CUT", "BURNT")
HARVEST_PROBS: Final[tuple[float, ...]] = (0.75, 0.25)
COMMODITY_TICKER: Final[str] = "SB=F"

CANE_DELIVERIES_COLUMNS: Final[tuple[str, ...]] = (
    "ticket_id",
    "delivery_date",
    "zone_id",
    "harvest_method",
    "cane_weight_tons",
    "ccs_pct",
    "trash_impurity_pct",
    "ingested_date",
    "source_batch_id",
)

MARKET_QUOTES_COLUMNS: Final[tuple[str, ...]] = (
    "trade_date",
    "commodity_ticker",
    "close_price_cents_lb",
    "usd_thb_rate",
    "ingested_date",
    "source_batch_id",
)


def build_source_batch_id(as_of_date: date, seed: int = DEFAULT_SEED) -> str:
    """Create a deterministic batch identifier for idempotent staging loads."""
    return f"batch_{as_of_date.strftime('%Y%m%d')}_seed{seed}"


def generate_cane_deliveries(
    days: int = 30,
    loads_per_day: int = 120,
    end_date: date | None = None,
    seed: int = DEFAULT_SEED,
    zones: Sequence[str] = DEFAULT_ZONES,
) -> pd.DataFrame:
    """Generate synthetic cane delivery tickets with realistic domain correlations.

    Domain correlations modeled:
    - FRESH_CUT (75%) has lower trash impurity (~4.2% mean) than BURNT (25%, ~8.8% mean).
    - Higher trash_impurity_pct negatively affects ccs_pct (Commercial Cane Sugar).
    """
    if days <= 0:
        raise ValueError("days must be a positive integer.")
    if loads_per_day <= 0:
        raise ValueError("loads_per_day must be a positive integer.")
    if not zones:
        raise ValueError("zones must contain at least one zone identifier.")

    rng = np.random.default_rng(seed)
    ingested_date = end_date or date.today()
    start_date = ingested_date - timedelta(days=days - 1)
    batch_id = build_source_batch_id(ingested_date, seed=seed)

    total_rows = days * loads_per_day
    date_list = [
        start_date + timedelta(days=day_offset)
        for day_offset in range(days)
        for _ in range(loads_per_day)
    ]

    zone_ids = rng.choice(list(zones), size=total_rows)
    harvest_methods = rng.choice(
        list(HARVEST_METHODS),
        size=total_rows,
        p=list(HARVEST_PROBS),
    )

    is_burnt = harvest_methods == "BURNT"

    # Cane weight per truckload in metric tons (typical haul range 10 - 45 tons)
    cane_weight_tons = np.clip(
        rng.normal(loc=24.5, scale=4.8, size=total_rows),
        10.0,
        45.0,
    )

    # Trash/impurity %: BURNT (~8.8% mean) vs FRESH_CUT (~4.2% mean)
    trash_means = np.where(is_burnt, 8.8, 4.2)
    trash_stds = np.where(is_burnt, 1.9, 1.2)
    trash_impurity_pct = np.clip(
        rng.normal(loc=trash_means, scale=trash_stds),
        0.5,
        25.0,
    )

    # CCS% (Commercial Cane Sugar): baseline ~12.8%, slightly reduced by trash & burning
    base_ccs = rng.normal(loc=13.2, scale=0.85, size=total_rows)
    trash_penalty = 0.22 * trash_impurity_pct
    burnt_penalty = np.where(is_burnt, 0.35, 0.0)
    ccs_pct = np.clip(base_ccs - trash_penalty - burnt_penalty, 6.0, 17.0)

    ticket_ids = [
        f"TKT-{d.strftime('%Y%m%d')}-{idx % loads_per_day + 1:05d}"
        for idx, d in enumerate(date_list)
    ]

    df = pd.DataFrame(
        {
            "ticket_id": ticket_ids,
            "delivery_date": date_list,
            "zone_id": zone_ids,
            "harvest_method": harvest_methods,
            "cane_weight_tons": np.round(cane_weight_tons, 3),
            "ccs_pct": np.round(ccs_pct, 3),
            "trash_impurity_pct": np.round(trash_impurity_pct, 3),
            "ingested_date": [ingested_date] * total_rows,
            "source_batch_id": [batch_id] * total_rows,
        },
        columns=list(CANE_DELIVERIES_COLUMNS),
    )
    return df


def generate_market_quotes(
    days: int = 30,
    end_date: date | None = None,
    seed: int = DEFAULT_SEED,
    commodity_ticker: str = COMMODITY_TICKER,
) -> pd.DataFrame:
    """Generate synthetic weekday market quotes for ICE Sugar No. 11 and USD/THB.

    Weekends (Saturday/Sunday) are intentionally omitted so downstream BigQuery
    SQL demonstrates calendar forward-filling via LAST_VALUE(... IGNORE NULLS).
    """
    if days <= 0:
        raise ValueError("days must be a positive integer.")

    rng = np.random.default_rng(seed + 1000)
    ingested_date = end_date or date.today()
    start_date = ingested_date - timedelta(days=days - 1)
    batch_id = build_source_batch_id(ingested_date, seed=seed)

    # Include only Mon (0) through Fri (4) as trading days
    trading_dates = [
        start_date + timedelta(days=offset)
        for offset in range(days)
        if (start_date + timedelta(days=offset)).weekday() < 5
    ]

    n_days = len(trading_dates)
    if n_days == 0:
        return pd.DataFrame(columns=list(MARKET_QUOTES_COLUMNS))

    # Synthetic random walk for SB=F close price (cents/lb) and USD/THB FX rate
    sugar_steps = rng.normal(loc=0.02, scale=0.35, size=n_days)
    sugar_prices = np.clip(20.5 + np.cumsum(sugar_steps), 12.0, 32.0)

    fx_steps = rng.normal(loc=0.0, scale=0.12, size=n_days)
    usd_thb_rates = np.clip(34.5 + np.cumsum(fx_steps), 30.0, 40.0)

    df = pd.DataFrame(
        {
            "trade_date": trading_dates,
            "commodity_ticker": [commodity_ticker] * n_days,
            "close_price_cents_lb": np.round(sugar_prices, 4),
            "usd_thb_rate": np.round(usd_thb_rates, 4),
            "ingested_date": [ingested_date] * n_days,
            "source_batch_id": [batch_id] * n_days,
        },
        columns=list(MARKET_QUOTES_COLUMNS),
    )
    return df
