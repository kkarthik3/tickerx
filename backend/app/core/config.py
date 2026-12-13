"""Centralised configuration.

Every setting comes from environment variables prefixed ``UTP_`` (or a ``.env`` file in the
backend folder). Secrets (broker keys, tokens) are NOT configured here: they live in the OS
keyring, see :mod:`app.core.secrets`.
"""
from __future__ import annotations

from functools import lru_cache
import os
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parents[2]
PROJECT_DIR = BACKEND_DIR.parent
SOURCE_PROJECTS_DIR = PROJECT_DIR.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="UTP_", env_file=BACKEND_DIR / ".env", extra="ignore"
    )

    env: str = Field("development", description="development | production | test")
    host: str = "127.0.0.1"
    port: int = 8800
    data_dir: Path = PROJECT_DIR / "data"
    database_url: str = ""  # default: sqlite file in data_dir
    log_level: str = "INFO"
    log_json: bool = True

    # Auth
    jwt_secret: str = ""  # default: generated once and kept in the OS keyring
    access_token_minutes: int = 30
    refresh_token_days: int = 14
    cors_origins: list[str] = ["http://localhost:5173", "http://127.0.0.1:5173"]

    # Secrets backend: "keyring" (OS credential store), "file" (encrypted file, for containers and
    # hosts without a credential store) or "memory" (tests only)
    secrets_backend: str = "keyring"
    secrets_file: Path | None = None  # default <data_dir>/secrets.enc
    secrets_key: str = ""  # passphrase or Fernet key for the file backend; default: <data_dir>/secrets.key
    keyring_service: str = "unified-trading-platform"

    # Background work
    job_workers: int = 4
    job_retention_seconds: int = 3600
    scheduler_enabled: bool = True

    # Market data (Phase 2)
    market_default_provider: str = "yahoo"  # used until an admin picks one in Data Sources
    quote_hub_enabled: bool = True
    nse_holidays_on_start: bool = True  # fetch the NSE holiday list at startup if none is stored

    # Research & fundamentals (Phase 4)
    auto_fundamentals: bool = True  # MIT_AUTO_FUNDAMENTALS: fetch Yahoo fundamentals when none are imported
    nse_filings_feed: bool = True  # MIT_NSE_FEED: import official results from NSE's XBRL feed every 15 min
    screener_watch: bool = True  # MIT_SCREENER_WATCH: import Screener.in exports saved to screener_import_dir
    screener_import_dir: Path = Path.home() / "Downloads"  # MIT_IMPORT_DIR
    # Bull vs Bear runs the local `claude` CLI (dalal). An AI tool: off until the organisation approves it.
    debate_enabled: bool = False
    claude_cli: str = "claude"

    # Frontend build served by the API in production
    frontend_dist: Path = PROJECT_DIR / "frontend" / "dist"

    # Read-only reference to the PyneCore corpus (never copied, see docs/ASSESSMENT.md §1.3)
    pynecore_dir: Path = SOURCE_PROJECTS_DIR / "pynecore-strategies"
    marketlab_dir: Path = SOURCE_PROJECTS_DIR / "market-lab"  # Phase 7: read-only, for importing its saved bars
    lab_extend_daily: bool = True  # market-lab: extend the lab's history each evening after 16:00 IST
    # Phase 6: the separate PyneCore runtime (runtimes/pyne, versions pinned to the corpus's uv.lock) and the
    # longest a single script run may take
    pyne_python: Path = PROJECT_DIR / "runtimes" / "pyne" / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    pyne_timeout: int = 600
    pyne_catalog_on_start: bool = True   # index the corpus at the first start that finds it

    # Order-flow desk (Phase 5): the last Tredye feed snapshot tredye-noti saved, read only (never copied)
    flow_snapshot_file: Path = SOURCE_PROJECTS_DIR / "tredye-noti" / "data" / "last-live-snapshot.json"

    @property
    def resolved_database_url(self) -> str:
        if self.database_url:
            return self.database_url
        return f"sqlite:///{(self.data_dir / 'utp.db').as_posix()}"

    @property
    def is_test(self) -> bool:
        return self.env == "test"


@lru_cache
def get_settings() -> Settings:
    s = Settings()
    s.data_dir.mkdir(parents=True, exist_ok=True)
    return s
