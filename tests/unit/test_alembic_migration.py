"""Unit tests verifying Alembic migrations and database schema evolution."""

from pathlib import Path

from alembic.config import Config
from sqlalchemy import create_engine, inspect

from alembic import command


def test_alembic_migration_upgrade_and_downgrade(tmp_path: Path, monkeypatch):
    """Verify that Alembic migrations run cleanly up to head and down to base."""
    db_file = tmp_path / "alembic_test.db"
    db_url = f"sqlite:///{db_file}"

    # Configure Alembic to target the isolated test database
    monkeypatch.setenv("DATABASE_URL", db_url)
    alembic_cfg = Config("alembic.ini")
    alembic_cfg.set_main_option("sqlalchemy.url", db_url)

    # 1. Run upgrade to head
    command.upgrade(alembic_cfg, "head")

    # 2. Inspect created tables
    engine = create_engine(db_url)
    try:
        inspector = inspect(engine)
        tables = inspector.get_table_names()

        assert "daily_bars" in tables
        assert "ingestion_audit" in tables
        assert "corporate_actions" in tables
        assert "alembic_version" in tables

        # Verify daily_bars columns
        bar_cols = {c["name"] for c in inspector.get_columns("daily_bars")}
        assert {
            "id",
            "symbol",
            "trade_date",
            "open",
            "high",
            "low",
            "close",
            "volume",
            "source",
        }.issubset(bar_cols)

        # Verify ingestion_audit columns
        audit_cols = {c["name"] for c in inspector.get_columns("ingestion_audit")}
        assert {
            "run_id",
            "provider",
            "dataset",
            "symbol",
            "status",
            "fetched_count",
            "persisted_count",
        }.issubset(audit_cols)

        # Verify corporate_actions columns
        corp_cols = {c["name"] for c in inspector.get_columns("corporate_actions")}
        assert {
            "event_id",
            "symbol",
            "action_type",
            "ex_date",
            "currency",
            "source",
        }.issubset(corp_cols)
    finally:
        engine.dispose()

    # 3. Test downgrade to base
    command.downgrade(alembic_cfg, "base")

    engine2 = create_engine(db_url)
    try:
        inspector2 = inspect(engine2)
        tables_after = inspector2.get_table_names()
        assert "daily_bars" not in tables_after
        assert "ingestion_audit" not in tables_after
        assert "corporate_actions" not in tables_after
    finally:
        engine2.dispose()
