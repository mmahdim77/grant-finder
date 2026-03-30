from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import os


DEFAULT_SITE_URL = (
    "https://innovation.ised-isde.canada.ca/innovation/s/list-liste"
    "?language=en_CA&token=a0BMm000006gpdqMAA"
)


@dataclass(frozen=True)
class Settings:
    workspace_root: Path
    dataset_path: Path
    state_dir: Path
    logs_dir: Path
    site_url: str
    language: str
    request_timeout_seconds: int
    detail_concurrency: int
    scroll_pause_seconds: float
    max_scroll_iterations: int
    stable_scroll_iterations: int
    headless: bool
    postgres_host: str
    postgres_port: int
    postgres_database: str
    postgres_user: str
    postgres_password: str

    @property
    def token_endpoint(self) -> str:
        return "https://innovation.ised-isde.canada.ca/innovation/IC_ReadOnlyApexActionToken"

    @property
    def action_endpoint(self) -> str:
        return "https://innovation.ised-isde.canada.ca/innovation/IC_ReadOnlyApexAction"


def load_settings(workspace_root: Path) -> Settings:
    data_dir = workspace_root / ".data"
    state_dir = data_dir / "state"
    logs_dir = workspace_root / "logs"
    return Settings(
        workspace_root=workspace_root,
        dataset_path=Path(
            os.getenv(
                "IC_PROGRAMS_DATASET",
                workspace_root
                / "Datasets"
                / "ic_programs_and_services__ic_programmes_et_services_2025_07.xlsx",
            )
        ),
        state_dir=state_dir,
        logs_dir=logs_dir,
        site_url=os.getenv("IC_PROGRAMS_SITE_URL", DEFAULT_SITE_URL),
        language=os.getenv("IC_PROGRAMS_LANGUAGE", "en_CA"),
        request_timeout_seconds=int(os.getenv("IC_PROGRAMS_TIMEOUT_SECONDS", "45")),
        detail_concurrency=int(os.getenv("IC_PROGRAMS_DETAIL_CONCURRENCY", "12")),
        scroll_pause_seconds=float(os.getenv("IC_PROGRAMS_SCROLL_PAUSE_SECONDS", "0.75")),
        max_scroll_iterations=int(os.getenv("IC_PROGRAMS_MAX_SCROLLS", "140")),
        stable_scroll_iterations=int(os.getenv("IC_PROGRAMS_STABLE_SCROLLS", "8")),
        headless=os.getenv("IC_PROGRAMS_HEADLESS", "true").lower() != "false",
        postgres_host=os.getenv("IC_PROGRAMS_PGHOST", "localhost"),
        postgres_port=int(os.getenv("IC_PROGRAMS_PGPORT", "5432")),
        postgres_database=os.getenv("IC_PROGRAMS_PGDATABASE", "publicus_grants"),
        postgres_user=os.getenv("IC_PROGRAMS_PGUSER", "publicus_grants_user"),
        postgres_password=os.getenv("IC_PROGRAMS_PGPASSWORD", ""),
    )

