"""Run Alembic migrations programmatically (used at startup and by `python -m app.db.migrate`)."""
from __future__ import annotations

from alembic import command
from alembic.config import Config

from app.core.config import BACKEND_DIR, get_settings
from app.db.base import get_engine


def alembic_config(url: str | None = None) -> Config:
    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "app" / "db" / "migrations"))
    cfg.set_main_option("sqlalchemy.url", url or get_settings().resolved_database_url)
    return cfg


def upgrade_head() -> None:
    """Upgrade using the already-initialised engine (works for in-memory test databases)."""
    cfg = alembic_config()
    with get_engine().begin() as conn:
        cfg.attributes["connection"] = conn
        command.upgrade(cfg, "head")


if __name__ == "__main__":
    from app.db.base import init_engine
    init_engine(get_settings().resolved_database_url)
    upgrade_head()
    print("Database upgraded to head")
