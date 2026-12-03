"""Unit tests for the local interactive analytics dashboard generator."""

from __future__ import annotations

from datetime import date

from ingestion.build_dashboard import compute_dashboard_payload, render_dashboard_html
from ingestion.generate_synthetic_data import (
    generate_cane_deliveries,
    generate_market_quotes,
)


def test_compute_dashboard_payload_and_render_html() -> None:
    """Verify dashboard payload contains expected aggregates and renders valid HTML."""
    fixed_end = date(2026, 12, 3)
    deliveries = generate_cane_deliveries(days=14, loads_per_day=50, end_date=fixed_end, seed=42)
    market = generate_market_quotes(days=14, end_date=fixed_end, seed=42)

    payload = compute_dashboard_payload(deliveries, market)

    assert len(payload["zones"]) == 5
    assert len(payload["mart_rows"]) > 0
    assert "ALL" in payload["method_stats"]
    assert payload["method_stats"]["ALL"]["BURNT"]["avg_trash_pct"] > (
        payload["method_stats"]["ALL"]["FRESH_CUT"]["avg_trash_pct"]
    )
    assert len(payload["scatter_points"]) > 0

    html = render_dashboard_html(payload)
    assert "<!DOCTYPE html>" in html
    assert "Sugar &amp; Ag Commodities Warehouse" in html
    assert "valuePriceChart" in html
    assert "scatterChart" in html
