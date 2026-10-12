"""PostgreSQL dialect, DDL compilation, schema compatibility, and live integration tests."""

import os
from datetime import UTC, date, datetime

import pytest
from sqlalchemy import create_engine
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import sessionmaker

from niftylens.common.types import CorporateActionType
from niftylens.etl.corporate_actions import CorporateActionEvent
from niftylens.storage.database import Base
from niftylens.storage.models import (
    CorporateActionModel,
    DailyBarModel,
    IngestionAuditModel,
)
from niftylens.storage.repository import (
    CorporateActionRepository,
    DailyBarRepository,
    IngestionAuditRepository,
)


def test_postgresql_ddl_and_dialect_compilation():
    """Verify all ORM models compile cleanly to valid PostgreSQL DDL without errors."""
    engine = create_engine("postgresql+psycopg2://mock_user:mock_pass@localhost:5432/mock_db")
    dialect = engine.dialect

    # 1. Compile CreateTable for DailyBarModel
    from sqlalchemy.schema import CreateTable

    bar_ddl = str(CreateTable(DailyBarModel.__table__).compile(dialect=dialect))
    assert "daily_bars" in bar_ddl
    assert "BIGINT" in bar_ddl.upper() or "BIGINTEGER" in bar_ddl.upper()
    assert "TIMESTAMP WITH TIME ZONE" in bar_ddl.upper()
    assert "uq_daily_bars_symbol_trade_date" in bar_ddl

    # 2. Compile CreateTable for CorporateActionModel
    ca_ddl = str(CreateTable(CorporateActionModel.__table__).compile(dialect=dialect))
    assert "corporate_actions" in ca_ddl
    assert "event_id" in ca_ddl
    assert "TIMESTAMP WITH TIME ZONE" in ca_ddl.upper()

    # 3. Compile CreateTable for IngestionAuditModel
    audit_ddl = str(CreateTable(IngestionAuditModel.__table__).compile(dialect=dialect))
    assert "ingestion_audit" in audit_ddl
    assert "run_id" in audit_ddl
    assert "TIMESTAMP WITH TIME ZONE" in audit_ddl.upper()


def test_postgresql_upsert_statement_generation():
    """Verify PostgreSQL-specific ON CONFLICT DO UPDATE statement generates valid SQL."""
    engine = create_engine("postgresql+psycopg2://mock_user:mock_pass@localhost:5432/mock_db")
    dialect = engine.dialect

    records = [
        {
            "symbol": "TCS",
            "trade_date": date(2025, 1, 15),
            "open": 3500.0,
            "high": 3550.0,
            "low": 3480.0,
            "close": 3520.0,
            "volume": 1_000_000,
            "source": "YAHOO_FINANCE",
            "retrieved_at": datetime.now(UTC),
            "turnover": None,
            "vwap": None,
        }
    ]

    stmt = pg_insert(DailyBarModel).values(records)
    update_dict = {
        "open": stmt.excluded.open,
        "high": stmt.excluded.high,
        "low": stmt.excluded.low,
        "close": stmt.excluded.close,
        "volume": stmt.excluded.volume,
        "source": stmt.excluded.source,
        "retrieved_at": stmt.excluded.retrieved_at,
    }
    upsert_stmt = stmt.on_conflict_do_update(
        constraint="uq_daily_bars_symbol_trade_date",
        set_=update_dict,
    )

    compiled_sql = str(upsert_stmt.compile(dialect=dialect))
    assert "INSERT INTO daily_bars" in compiled_sql
    assert "ON CONFLICT ON CONSTRAINT uq_daily_bars_symbol_trade_date DO UPDATE" in compiled_sql
    assert "open = excluded.open" in compiled_sql.lower()
    assert "close = excluded.close" in compiled_sql.lower()


def get_live_postgres_url() -> str | None:
    """Read PostgreSQL connection URL from environment if configured."""
    return os.environ.get("TEST_POSTGRES_URL") or os.environ.get("POSTGRES_URL")


@pytest.mark.skipif(
    get_live_postgres_url() is None,
    reason=(
        "Live PostgreSQL testing skipped: No TEST_POSTGRES_URL configured. "
        "Host PostgreSQL 17 is running on localhost:5432 but requires explicit user credentials."
    ),
)
def test_live_postgresql_database_integration():
    """Live PostgreSQL integration test exercising all 9 database verification requirements:

    1. Database connection and schema creation.
    2. Daily bar insertion and idempotent upserts.
    3. Unique symbol/date constraints enforcement.
    4. Corporate-action persistence and point-in-time querying.
    5. Ingestion audit persistence and retrieval.
    6. Transaction rollback after simulated failure.
    7. Query results, timezone-awareness (UTC), and date type consistency.
    8. Re-running ingestion without duplicate records.
    9. Atomicity and table cleanup.
    """
    from sqlalchemy import inspect
    from sqlalchemy.exc import IntegrityError

    pg_url = get_live_postgres_url()
    assert pg_url is not None

    engine = create_engine(pg_url)
    Base.metadata.create_all(engine)

    # 1. Verify schema creation
    inspector = inspect(engine)
    tables = inspector.get_table_names()
    assert "daily_bars" in tables
    assert "corporate_actions" in tables
    assert "ingestion_audit" in tables

    session_factory = sessionmaker(bind=engine)

    with session_factory() as session:
        bar_repo = DailyBarRepository(session)
        corp_repo = CorporateActionRepository(session)
        audit_repo = IngestionAuditRepository(session)

        test_symbol = "TCS_PG_TEST"
        test_date = date(2025, 1, 1)
        now_utc = datetime.now(UTC)

        # 2. Test initial bar insertion
        records = [
            {
                "symbol": test_symbol,
                "trade_date": test_date,
                "open": 3500.0,
                "high": 3550.0,
                "low": 3480.0,
                "close": 3520.0,
                "volume": 500_000,
                "source": "YAHOO_FINANCE",
                "retrieved_at": now_utc,
            }
        ]
        inserted = bar_repo.upsert_bars(records)
        session.commit()
        assert inserted == 1

        # 3. Test idempotent upsert (re-insert with modified close)
        records[0]["close"] = 3525.0
        updated = bar_repo.upsert_bars(records)
        session.commit()
        assert updated == 1

        bars = bar_repo.get_bars(test_symbol)
        assert len(bars) == 1
        assert bars.iloc[0]["close"] == 3525.0

        # 4. Test unique constraint violation on direct raw insert bypassing upsert
        raw_duplicate = DailyBarModel(
            symbol=test_symbol,
            trade_date=test_date,
            open=3500.0,
            high=3550.0,
            low=3480.0,
            close=3520.0,
            volume=500_000,
            source="YAHOO_FINANCE",
            retrieved_at=now_utc,
        )
        session.add(raw_duplicate)
        with pytest.raises(IntegrityError):
            session.commit()
        session.rollback()

        # 5. Test Corporate Action persistence
        ca = CorporateActionEvent(
            symbol=test_symbol,
            ex_date=date(2025, 1, 15),
            action_type=CorporateActionType.CASH_DIVIDEND,
            dividend_amount=25.0,
            source="YAHOO_FINANCE",
            is_synthetic=False,
        )
        corp_repo.upsert_action(ca)
        session.commit()
        actions = corp_repo.get_actions(test_symbol)
        assert len(actions) == 1
        assert actions[0].dividend_amount == 25.0

        # 6. Test Ingestion Audit persistence & retrieval
        audit_entry = IngestionAuditModel(
            run_id="pg_test_run_001",
            provider="YAHOO_FINANCE",
            dataset="DAILY_OHLCV",
            symbol=test_symbol,
            start_date=date(2025, 1, 1),
            end_date=date(2025, 1, 31),
            status="SUCCESS",
            fetched_count=1,
            accepted_count=1,
            rejected_count=0,
            persisted_count=1,
            snapshot_id="snap_pg_001",
            snapshot_checksum="sha256_mock_hash",
            snapshot_path="data/raw/snap_pg_001.json",
            started_at=now_utc,
            completed_at=now_utc,
        )
        audit_repo.record_audit(audit_entry)
        session.commit()

        retrieved_audit = audit_repo.get_audit("pg_test_run_001")
        assert retrieved_audit is not None
        assert retrieved_audit.symbol == test_symbol
        assert retrieved_audit.snapshot_checksum == "sha256_mock_hash"

        # 7. Test transaction rollback after simulated failure
        try:
            # Add an invalid action without required symbol
            bad_action = CorporateActionModel(
                event_id="bad_event_001",
                symbol=None,  # Not null violation
                action_type="CASH_DIVIDEND",
                ex_date=test_date,
            )
            session.add(bad_action)
            session.commit()
        except IntegrityError:
            session.rollback()

        # Verify database remained uncorrupted after rollback
        recovered_bars = bar_repo.get_bars(test_symbol)
        assert len(recovered_bars) == 1

        # 8. Test query results, timezone-awareness, and date consistency
        assert isinstance(recovered_bars.iloc[0]["trade_date"], date)
        retrieved_dt = recovered_bars.iloc[0]["retrieved_at"]
        assert retrieved_dt is not None
        if hasattr(retrieved_dt, "tzinfo"):
            assert retrieved_dt.tzinfo is not None

        # 9. Test re-running ingestion batch (zero new duplicates)
        re_run_inserted = bar_repo.upsert_bars(records)
        session.commit()
        assert re_run_inserted == 1
        assert bar_repo.count_bars(test_symbol) == 1

        # Cleanup test records
        session.execute(DailyBarModel.__table__.delete().where(DailyBarModel.symbol == test_symbol))
        session.execute(
            CorporateActionModel.__table__.delete().where(
                CorporateActionModel.symbol == test_symbol
            )
        )
        session.execute(
            IngestionAuditModel.__table__.delete().where(IngestionAuditModel.symbol == test_symbol)
        )
        session.commit()
