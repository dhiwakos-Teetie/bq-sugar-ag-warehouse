"""Generate a self-contained interactive HTML analytics dashboard from staging data.

Computes Core & Feature Mart metrics locally (mirroring the BigQuery SQL logic)
and writes an interactive Chart.js dashboard to `data_preview/dashboard.html`.

Usage:
    python -m ingestion.build_dashboard --days 60
"""

from __future__ import annotations

import argparse
import json
import logging
from pathlib import Path
from typing import Any, Sequence

import numpy as np
import pandas as pd

from ingestion.generate_synthetic_data import (
    DEFAULT_SEED,
    generate_cane_deliveries,
    generate_market_quotes,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s",
)
logger = logging.getLogger(__name__)

CENTS_LB_TO_USD_TON = 22.0462262


def compute_dashboard_payload(
    deliveries_df: pd.DataFrame,
    market_df: pd.DataFrame,
) -> dict[str, Any]:
    """Compute Core + Feature Mart aggregates and chart payloads."""
    df = deliveries_df.copy()
    df["delivery_date"] = pd.to_datetime(df["delivery_date"]).dt.date
    df["net_clean_cane_tons"] = df["cane_weight_tons"] * (
        1.0 - df["trash_impurity_pct"] / 100.0
    )
    df["recoverable_sugar_tons"] = df["net_clean_cane_tons"] * (df["ccs_pct"] / 100.0)

    mkt = market_df.copy()
    mkt["trade_date"] = pd.to_datetime(mkt["trade_date"]).dt.date
    mkt["sugar_price_usd_per_ton"] = mkt["close_price_cents_lb"] * CENTS_LB_TO_USD_TON
    mkt["sugar_price_thb_per_ton"] = mkt["sugar_price_usd_per_ton"] * mkt["usd_thb_rate"]

    min_date = min(df["delivery_date"].min(), mkt["trade_date"].min())
    max_date = max(df["delivery_date"].max(), mkt["trade_date"].max())
    cal = pd.DataFrame(
        {"cal_date": pd.date_range(min_date, max_date, freq="D").date}
    )
    cal = cal.merge(
        mkt[["trade_date", "sugar_price_thb_per_ton"]],
        left_on="cal_date",
        right_on="trade_date",
        how="left",
    )
    cal["spot_sugar_thb_per_ton"] = cal["sugar_price_thb_per_ton"].ffill().bfill()

    # Daily zone mart table
    def _agg_zone(group: pd.DataFrame) -> pd.Series:
        gross = float(group["cane_weight_tons"].sum())
        sugar = float(group["recoverable_sugar_tons"].sum())
        w_trash = float((group["trash_impurity_pct"] * group["cane_weight_tons"]).sum() / gross)
        w_ccs = float((group["ccs_pct"] * group["cane_weight_tons"]).sum() / gross)
        burnt_ratio = float((group["harvest_method"] == "BURNT").mean())
        return pd.Series(
            {
                "delivery_loads": int(len(group)),
                "total_gross_cane_tons": round(gross, 2),
                "total_recoverable_sugar_tons": round(sugar, 2),
                "weighted_avg_impurity_pct": round(w_trash, 3),
                "weighted_avg_ccs_pct": round(w_ccs, 3),
                "burnt_cane_ratio": round(burnt_ratio, 4),
            }
        )

    mart = (
        df.groupby(["delivery_date", "zone_id"], as_index=False)
        .apply(_agg_zone, include_groups=False)
        .rename(columns={"delivery_date": "feature_date"})
        .sort_values(["zone_id", "feature_date"])
    )
    mart = mart.merge(
        cal[["cal_date", "spot_sugar_thb_per_ton"]],
        left_on="feature_date",
        right_on="cal_date",
        how="left",
    ).drop(columns=["cal_date"])
    mart["spot_sugar_thb_per_ton"] = mart["spot_sugar_thb_per_ton"].round(2)
    mart["simulated_gross_sugar_value_thb"] = (
        mart["total_recoverable_sugar_tons"] * mart["spot_sugar_thb_per_ton"]
    ).round(0)
    mart["rolling_7d_impurity_pct"] = (
        mart.groupby("zone_id")["weighted_avg_impurity_pct"]
        .transform(lambda s: s.rolling(window=7, min_periods=1).mean())
        .round(3)
    )
    mart["feature_date"] = mart["feature_date"].astype(str)

    # Harvest method summary per zone + ALL
    method_stats: dict[str, dict[str, dict[str, float]]] = {}
    zones = sorted(df["zone_id"].unique().tolist())
    for z in ["ALL"] + zones:
        sub = df if z == "ALL" else df[df["zone_id"] == z]
        z_stats: dict[str, dict[str, float]] = {}
        for method in ("FRESH_CUT", "BURNT"):
            m_sub = sub[sub["harvest_method"] == method]
            z_stats[method] = {
                "loads": int(len(m_sub)),
                "avg_trash_pct": round(float(m_sub["trash_impurity_pct"].mean()), 2)
                if len(m_sub)
                else 0.0,
                "avg_ccs_pct": round(float(m_sub["ccs_pct"].mean()), 2)
                if len(m_sub)
                else 0.0,
            }
        method_stats[z] = z_stats

    # Deterministic scatter sample (max 400 points per zone for fast rendering)
    scatter_sample = df.sample(
        n=min(600, len(df)),
        random_state=DEFAULT_SEED,
    )[["zone_id", "harvest_method", "trash_impurity_pct", "ccs_pct"]].copy()
    scatter_records = [
        {
            "zone": row.zone_id,
            "method": row.harvest_method,
            "x": round(float(row.trash_impurity_pct), 2),
            "y": round(float(row.ccs_pct), 2),
        }
        for row in scatter_sample.itertuples(index=False)
    ]

    return {
        "zones": zones,
        "date_range": {"start": str(min_date), "end": str(max_date)},
        "mart_rows": mart.to_dict(orient="records"),
        "method_stats": method_stats,
        "scatter_points": scatter_records,
    }


def render_dashboard_html(payload: dict[str, Any]) -> str:
    """Render a self-contained dark-mode Chart.js HTML dashboard."""
    data_json = json.dumps(payload)
    date_start = payload["date_range"]["start"]
    date_end = payload["date_range"]["end"]

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Sugar &amp; Ag Commodities Warehouse — Interactive Dashboard</title>
  <script src="https://cdn.jsdelivr.net/npm/chart.js@4.4.3/dist/chart.umd.min.js"></script>
  <style>
    :root {{
      --bg: #0f172a;
      --card: #1e293b;
      --border: #334155;
      --text: #f8fafc;
      --muted: #94a3b8;
      --accent: #38bdf8;
      --green: #34d399;
      --amber: #fbbf24;
      --rose: #fb7185;
    }}
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0;
      padding: 24px;
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      background: var(--bg);
      color: var(--text);
    }}
    header {{
      display: flex;
      flex-wrap: wrap;
      justify-content: space-between;
      align-items: center;
      gap: 16px;
      margin-bottom: 24px;
    }}
    h1 {{ margin: 0; font-size: 1.5rem; }}
    .subtitle {{ color: var(--muted); font-size: 0.9rem; margin-top: 4px; }}
    .controls select {{
      background: var(--card);
      color: var(--text);
      border: 1px solid var(--border);
      padding: 8px 14px;
      border-radius: 8px;
      font-size: 0.95rem;
      cursor: pointer;
    }}
    .kpi-grid {{
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(185px, 1fr));
      gap: 14px;
      margin-bottom: 24px;
    }}
    .kpi {{
      background: var(--card);
      border: 1px solid var(--border);
      border-radius: 12px;
      padding: 16px;
    }}
    .kpi-label {{ color: var(--muted); font-size: 0.8rem; text-transform: uppercase; letter-spacing: 0.04em; }}
    .kpi-value {{ font-size: 1.55rem; font-weight: 700; margin-top: 6px; }}
    .charts-grid {{
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(460px, 1fr));
      gap: 18px;
    }}
    .chart-card {{
      background: var(--card);
      border: 1px solid var(--border);
      border-radius: 12px;
      padding: 18px;
    }}
    .chart-card h2 {{
      margin: 0 0 12px 0;
      font-size: 1rem;
      color: var(--text);
    }}
    .canvas-wrap {{ position: relative; height: 300px; }}
    footer {{
      margin-top: 24px;
      text-align: center;
      color: var(--muted);
      font-size: 0.8rem;
    }}
  </style>
</head>
<body>
  <header>
    <div>
      <h1>Sugar &amp; Ag Commodities Warehouse — Analytics Preview</h1>
      <div class="subtitle">100% Synthetic Telemetry + Forward-Filled ICE Sugar No. 11 (SB=F) | Window: {date_start} to {date_end}</div>
    </div>
    <div class="controls">
      <label for="zoneSelect" style="color:var(--muted); margin-right:8px;">Zone Filter:</label>
      <select id="zoneSelect"></select>
    </div>
  </header>

  <section class="kpi-grid">
    <div class="kpi"><div class="kpi-label">Gross Cane Delivered</div><div class="kpi-value" id="kpiGross">-</div></div>
    <div class="kpi"><div class="kpi-label">Recoverable Sugar</div><div class="kpi-value" id="kpiSugar" style="color:var(--green)">-</div></div>
    <div class="kpi"><div class="kpi-label">Weighted Avg CCS%</div><div class="kpi-value" id="kpiCcs" style="color:var(--accent)">-</div></div>
    <div class="kpi"><div class="kpi-label">Weighted Avg Trash%</div><div class="kpi-value" id="kpiTrash" style="color:var(--amber)">-</div></div>
    <div class="kpi"><div class="kpi-label">Burnt Cane Share</div><div class="kpi-value" id="kpiBurnt" style="color:var(--rose)">-</div></div>
    <div class="kpi"><div class="kpi-label">Simulated Value (THB)</div><div class="kpi-value" id="kpiVal" style="color:var(--green)">-</div></div>
  </section>

  <section class="charts-grid">
    <div class="chart-card">
      <h2>Daily Simulated Sugar Value (THB) vs Spot Price (THB/Ton)</h2>
      <div class="canvas-wrap"><canvas id="valuePriceChart"></canvas></div>
    </div>
    <div class="chart-card">
      <h2>Harvest Quality: FRESH_CUT vs BURNT</h2>
      <div class="canvas-wrap"><canvas id="harvestChart"></canvas></div>
    </div>
    <div class="chart-card">
      <h2>Trash Impurity % vs CCS % (Negative Correlation)</h2>
      <div class="canvas-wrap"><canvas id="scatterChart"></canvas></div>
    </div>
    <div class="chart-card">
      <h2>Daily Weighted CCS% &amp; 7-Day Rolling Impurity%</h2>
      <div class="canvas-wrap"><canvas id="trendChart"></canvas></div>
    </div>
  </section>

  <footer>
    Data Privacy Notice: All agricultural telemetry and zone metrics are synthetically generated (seed=42) for portfolio demonstration.
  </footer>

  <script>
    const PAYLOAD = {data_json};
    const zoneSelect = document.getElementById("zoneSelect");
    ["ALL", ...PAYLOAD.zones].forEach(z => {{
      const opt = document.createElement("option");
      opt.value = z;
      opt.textContent = z === "ALL" ? "All Zones (Combined)" : z;
      zoneSelect.appendChild(opt);
    }});

    let charts = {{}};
    const fmtNum = (n, dec = 0) => Number(n).toLocaleString("en-US", {{ maximumFractionDigits: dec, minimumFractionDigits: dec }});

    function aggregateDaily(zone) {{
      const rows = zone === "ALL"
        ? PAYLOAD.mart_rows
        : PAYLOAD.mart_rows.filter(r => r.zone_id === zone);

      const byDate = new Map();
      rows.forEach(r => {{
        if (!byDate.has(r.feature_date)) {{
          byDate.set(r.feature_date, {{
            date: r.feature_date,
            loads: 0,
            gross: 0,
            sugar: 0,
            trashNum: 0,
            ccsNum: 0,
            burntNum: 0,
            spot: r.spot_sugar_thb_per_ton,
            val: 0
          }});
        }}
        const d = byDate.get(r.feature_date);
        d.loads += r.delivery_loads;
        d.gross += r.total_gross_cane_tons;
        d.sugar += r.total_recoverable_sugar_tons;
        d.trashNum += r.weighted_avg_impurity_pct * r.total_gross_cane_tons;
        d.ccsNum += r.weighted_avg_ccs_pct * r.total_gross_cane_tons;
        d.burntNum += r.burnt_cane_ratio * r.delivery_loads;
        d.val += r.simulated_gross_sugar_value_thb;
      }});

      const series = Array.from(byDate.values()).sort((a, b) => a.date.localeCompare(b.date));
      series.forEach((d, idx) => {{
        d.wTrash = d.gross ? d.trashNum / d.gross : 0;
        d.wCcs = d.gross ? d.ccsNum / d.gross : 0;
        d.burntRatio = d.loads ? d.burntNum / d.loads : 0;
        const win = series.slice(Math.max(0, idx - 6), idx + 1);
        d.roll7Trash = win.reduce((acc, x) => acc + x.wTrash, 0) / win.length;
      }});
      return series;
    }}

    function destroyCharts() {{
      Object.values(charts).forEach(c => c.destroy());
      charts = {{}};
    }}

    function render(zone) {{
      destroyCharts();
      const series = aggregateDaily(zone);

      const totalGross = series.reduce((a, d) => a + d.gross, 0);
      const totalSugar = series.reduce((a, d) => a + d.sugar, 0);
      const totalLoads = series.reduce((a, d) => a + d.loads, 0);
      const totalVal = series.reduce((a, d) => a + d.val, 0);
      const avgCcs = totalGross ? series.reduce((a, d) => a + d.ccsNum, 0) / totalGross : 0;
      const avgTrash = totalGross ? series.reduce((a, d) => a + d.trashNum, 0) / totalGross : 0;
      const burntPct = totalLoads ? (series.reduce((a, d) => a + d.burntNum, 0) / totalLoads) * 100 : 0;

      document.getElementById("kpiGross").textContent = fmtNum(totalGross, 0) + " t";
      document.getElementById("kpiSugar").textContent = fmtNum(totalSugar, 0) + " t";
      document.getElementById("kpiCcs").textContent = fmtNum(avgCcs, 2) + "%";
      document.getElementById("kpiTrash").textContent = fmtNum(avgTrash, 2) + "%";
      document.getElementById("kpiBurnt").textContent = fmtNum(burntPct, 1) + "%";
      document.getElementById("kpiVal").textContent = "฿" + fmtNum(totalVal / 1e6, 2) + "M";

      const labels = series.map(d => d.date);

      charts.valuePrice = new Chart(document.getElementById("valuePriceChart"), {{
        type: "bar",
        data: {{
          labels,
          datasets: [
            {{
              label: "Gross Value (M THB)",
              data: series.map(d => +(d.val / 1e6).toFixed(2)),
              backgroundColor: "rgba(52, 211, 153, 0.55)",
              yAxisID: "y"
            }},
            {{
              label: "Spot Sugar (THB/Ton)",
              data: series.map(d => d.spot),
              type: "line",
              borderColor: "#38bdf8",
              tension: 0.25,
              pointRadius: 2,
              yAxisID: "y1"
            }}
          ]
        }},
        options: {{
          responsive: true,
          maintainAspectRatio: false,
          scales: {{
            x: {{ ticks: {{ color: "#94a3b8", maxTicksLimit: 10 }} }},
            y: {{ position: "left", ticks: {{ color: "#94a3b8" }} }},
            y1: {{ position: "right", grid: {{ drawOnChartArea: false }}, ticks: {{ color: "#38bdf8" }} }}
          }},
          plugins: {{ legend: {{ labels: {{ color: "#f8fafc" }} }} }}
        }}
      }});

      const ms = PAYLOAD.method_stats[zone];
      charts.harvest = new Chart(document.getElementById("harvestChart"), {{
        type: "bar",
        data: {{
          labels: ["FRESH_CUT", "BURNT"],
          datasets: [
            {{
              label: "Avg Trash Impurity %",
              data: [ms.FRESH_CUT.avg_trash_pct, ms.BURNT.avg_trash_pct],
              backgroundColor: ["#fbbf24", "#fb7185"]
            }},
            {{
              label: "Avg CCS %",
              data: [ms.FRESH_CUT.avg_ccs_pct, ms.BURNT.avg_ccs_pct],
              backgroundColor: ["#34d399", "#38bdf8"]
            }}
          ]
        }},
        options: {{
          responsive: true,
          maintainAspectRatio: false,
          scales: {{
            x: {{ ticks: {{ color: "#f8fafc" }} }},
            y: {{ ticks: {{ color: "#94a3b8" }} }}
          }},
          plugins: {{ legend: {{ labels: {{ color: "#f8fafc" }} }} }}
        }}
      }});

      const pts = zone === "ALL"
        ? PAYLOAD.scatter_points
        : PAYLOAD.scatter_points.filter(p => p.zone === zone);
      charts.scatter = new Chart(document.getElementById("scatterChart"), {{
        type: "scatter",
        data: {{
          datasets: [
            {{
              label: "FRESH_CUT",
              data: pts.filter(p => p.method === "FRESH_CUT"),
              backgroundColor: "rgba(52, 211, 153, 0.55)"
            }},
            {{
              label: "BURNT",
              data: pts.filter(p => p.method === "BURNT"),
              backgroundColor: "rgba(251, 113, 133, 0.65)"
            }}
          ]
        }},
        options: {{
          responsive: true,
          maintainAspectRatio: false,
          scales: {{
            x: {{ title: {{ display: true, text: "Trash Impurity %", color: "#94a3b8" }}, ticks: {{ color: "#94a3b8" }} }},
            y: {{ title: {{ display: true, text: "CCS %", color: "#94a3b8" }}, ticks: {{ color: "#94a3b8" }} }}
          }},
          plugins: {{ legend: {{ labels: {{ color: "#f8fafc" }} }} }}
        }}
      }});

      charts.trend = new Chart(document.getElementById("trendChart"), {{
        type: "line",
        data: {{
          labels,
          datasets: [
            {{
              label: "Weighted CCS %",
              data: series.map(d => +d.wCcs.toFixed(2)),
              borderColor: "#38bdf8",
              tension: 0.25,
              pointRadius: 2
            }},
            {{
              label: "Rolling 7d Trash %",
              data: series.map(d => +d.roll7Trash.toFixed(2)),
              borderColor: "#fbbf24",
              tension: 0.25,
              pointRadius: 2
            }}
          ]
        }},
        options: {{
          responsive: true,
          maintainAspectRatio: false,
          scales: {{
            x: {{ ticks: {{ color: "#94a3b8", maxTicksLimit: 10 }} }},
            y: {{ ticks: {{ color: "#94a3b8" }} }}
          }},
          plugins: {{ legend: {{ labels: {{ color: "#f8fafc" }} }} }}
        }}
      }});
    }}

    zoneSelect.addEventListener("change", () => render(zoneSelect.value));
    render("ALL");
  </script>
</body>
</html>
"""


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    """Parse CLI arguments for dashboard generation."""
    parser = argparse.ArgumentParser(
        description="Build interactive HTML analytics dashboard from synthetic data."
    )
    parser.add_argument(
        "--days",
        type=int,
        default=60,
        help="Days to generate if local preview parquet files do not exist (default: 60).",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("data_preview/dashboard.html"),
        help="Output HTML file path (default: data_preview/dashboard.html).",
    )
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    """Entry point for generating the interactive HTML dashboard."""
    args = parse_args(argv)
    deliveries_path = Path("data_preview/stg_cane_deliveries.parquet")
    market_path = Path("data_preview/stg_market_quotes.parquet")

    if deliveries_path.is_file() and market_path.is_file():
        deliveries_df = pd.read_parquet(deliveries_path)
        market_df = pd.read_parquet(market_path)
    else:
        deliveries_df = generate_cane_deliveries(days=args.days, seed=DEFAULT_SEED)
        market_df = generate_market_quotes(days=args.days, seed=DEFAULT_SEED)

    payload = compute_dashboard_payload(deliveries_df, market_df)
    html = render_dashboard_html(payload)

    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(html, encoding="utf-8")
    logger.info("Interactive dashboard generated at %s", args.output.resolve())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
