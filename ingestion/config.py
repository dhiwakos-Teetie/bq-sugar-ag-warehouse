"""Environment variable loader and BigQuery dataset configuration."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class WarehouseConfig:
    """Configuration for the Sugar & Ag Commodities BigQuery Warehouse."""

    project_id: str
    location: str
    dataset_stg: str
    dataset_core: str
    dataset_mart: str
    preview_dir: Path

    @property
    def stg_cane_deliveries_table(self) -> str:
        """Fully qualified BigQuery table ID for staging cane deliveries."""
        return f"{self.project_id}.{self.dataset_stg}.stg_cane_deliveries"

    @property
    def stg_market_quotes_table(self) -> str:
        """Fully qualified BigQuery table ID for staging market quotes."""
        return f"{self.project_id}.{self.dataset_stg}.stg_market_quotes"


def _load_dotenv_if_present(env_path: Path | None = None) -> None:
    """Load key=value pairs from a local .env file without overriding os.environ."""
    target = env_path or (Path.cwd() / ".env")
    if not target.is_file():
        return

    for raw_line in target.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


def load_config(require_project_id: bool = False) -> WarehouseConfig:
    """Load warehouse configuration from environment variables."""
    _load_dotenv_if_present()

    project_id = os.getenv("GCP_PROJECT_ID", "").strip()
    if require_project_id and (
        not project_id or project_id == "your-gcp-project-id"
    ):
        raise ValueError(
            "GCP_PROJECT_ID must be set to a valid GCP project ID when "
            "loading to BigQuery. Set it in your environment or .env file."
        )

    return WarehouseConfig(
        project_id=project_id or "local-dry-run-project",
        location=os.getenv("BQ_LOCATION", "asia-southeast1").strip(),
        dataset_stg=os.getenv("BQ_DATASET_STG", "stg_sugar_ag").strip(),
        dataset_core=os.getenv("BQ_DATASET_CORE", "core_sugar_ag").strip(),
        dataset_mart=os.getenv("BQ_DATASET_MART", "mart_sugar_ag").strip(),
        preview_dir=Path(os.getenv("DATA_PREVIEW_DIR", "data_preview")),
    )
