"""Unit tests for IngestionOrchestrator, idempotency, and audit trail."""

from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import pandas as pd
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from niftylens.adapters.base import BaseDataSourceAdapter
from niftylens.adapters.synthetic import SyntheticAdapter
from niftylens.common.exceptions import IngestionError
from niftylens.common.types import IngestionResult, IngestionStatus, InstrumentMetadata
from niftylens.etl.orchestrator import IngestionOrchestrator
from niftylens.storage.database import Base
from niftylens.storage.repository import DailyBarRepository, IngestionAuditRepository
from niftylens.storage.snapshot import RawSnapshotStore


@pytest.fixture
def isolated_orchestrator(tmp_path: Path):
    """Fixture providing an IngestionOrchestrator with isolated SQLite database and snapshot store."""
    db_file = tmp_path / "test_niftylens.db"
    engine = create_engine(f"sqlite:///{db_file}")
    Base.metadata.create_all(engine)
    session_factory = sessionmaker(bind=engine)

    snapshot_dir = tmp_path / "snapshots"
    snapshot_store = RawSnapshotStore(base_dir=snapshot_dir)

    adapter = SyntheticAdapter(seed=42)
    orchestrator = IngestionOrchestrator(
        adapter=adapter,
        snapshot_store=snapshot_store,
        session_factory=session_factory,
    )
    try:
        yield orchestrator, session_factory
    finally:
        engine.dispose()


def test_successful_synthetic_ingestion(isolated_orchestrator):
    """Verify full success pipeline: fetch -> snapshot -> normalize -> persist -> audit."""
    orchestrator, session_factory = isolated_orchestrator
    start_date = date(2024, 1, 1)
    end_date = date(2024, 1, 15)

    report = orchestrator.ingest(
        symbol="RELIANCE",
        start_date=start_date,
        end_date=end_date,
        seed=101,
    )

    assert report.status == IngestionStatus.SUCCESS
    assert report.symbol == "RELIANCE"
    assert report.fetched_count > 0
    assert report.accepted_count == report.fetched_count
    assert report.rejected_count == 0
    assert report.persisted_count == report.fetched_count
    assert report.snapshot_id is not None
    assert report.snapshot_checksum is not None
    assert Path(report.snapshot_path).exists()

    # Verify database contents
    with session_factory() as session:
        bar_repo = DailyBarRepository(session)
        audit_repo = IngestionAuditRepository(session)

        # Check daily bars persisted
        df = bar_repo.get_bars("RELIANCE", start_date, end_date)
        assert len(df) == report.persisted_count
        assert df["symbol"].iloc[0] == "RELIANCE"

        # Check audit entry created
        audit = audit_repo.get_audit(report.run_id)
        assert audit is not None
        assert audit.status == IngestionStatus.SUCCESS.value
        assert audit.persisted_count == report.persisted_count
        assert audit.snapshot_id == report.snapshot_id


def test_duplicate_ingestion_idempotency(isolated_orchestrator):
    """Verify repeated ingestion for the same range updates observations without duplicating rows."""
    orchestrator, session_factory = isolated_orchestrator
    start_date = date(2024, 1, 1)
    end_date = date(2024, 1, 15)

    # First run
    report1 = orchestrator.ingest("TCS", start_date, end_date, seed=55)
    assert report1.status == IngestionStatus.SUCCESS

    with session_factory() as session:
        count_first = DailyBarRepository(session).count_bars("TCS")
        assert count_first == report1.persisted_count

    # Second run for identical symbol and date range
    report2 = orchestrator.ingest("TCS", start_date, end_date, seed=55)
    assert report2.status == IngestionStatus.SUCCESS

    with session_factory() as session:
        count_second = DailyBarRepository(session).count_bars("TCS")
        # Invariant: Total persisted row count must remain exactly the same
        assert count_second == count_first


class PartiallyCorruptAdapter(BaseDataSourceAdapter):
    """Test adapter that intentionally outputs some corrupt rows (e.g. High < Low)."""

    @property
    def provider_name(self) -> str:
        return "MOCK_CORRUPT"

    def get_supported_instruments(self) -> list[InstrumentMetadata]:
        return []

    def fetch_daily_bars(
        self, symbol: str, start_date: date, end_date: date, **kwargs: Any
    ) -> IngestionResult:
        records = [
            # Valid row 1
            {
                "symbol": symbol,
                "trade_date": date(2024, 1, 1),
                "open": 100.0,
                "high": 105.0,
                "low": 95.0,
                "close": 102.0,
                "volume": 50000,
                "source": "MOCK",
                "retrieved_at": datetime.now(UTC),
            },
            # Corrupt row 2 (High < Open/Close)
            {
                "symbol": symbol,
                "trade_date": date(2024, 1, 2),
                "open": 100.0,
                "high": 90.0,  # Invalid: high < open
                "low": 85.0,
                "close": 98.0,
                "volume": 60000,
                "source": "MOCK",
                "retrieved_at": datetime.now(UTC),
            },
            # Corrupt row 3 (Negative volume)
            {
                "symbol": symbol,
                "trade_date": date(2024, 1, 3),
                "open": 100.0,
                "high": 105.0,
                "low": 95.0,
                "close": 102.0,
                "volume": -100,  # Invalid volume
                "source": "MOCK",
                "retrieved_at": datetime.now(UTC),
            },
            # Valid row 4
            {
                "symbol": symbol,
                "trade_date": date(2024, 1, 4),
                "open": 102.0,
                "high": 108.0,
                "low": 100.0,
                "close": 105.0,
                "volume": 70000,
                "source": "MOCK",
                "retrieved_at": datetime.now(UTC),
            },
        ]
        df = pd.DataFrame(records)
        return IngestionResult(
            provider=self.provider_name,
            symbol=symbol,
            start_date=start_date,
            end_date=end_date,
            retrieved_at=datetime.now(UTC),
            status=IngestionStatus.SUCCESS,
            record_count=len(df),
            data=df,
        )


def test_partial_ingestion_with_invalid_records(tmp_path: Path):
    """Verify that corrupt rows are rejected while valid rows are persisted with PARTIAL status."""
    db_file = tmp_path / "test_partial.db"
    engine = create_engine(f"sqlite:///{db_file}")
    Base.metadata.create_all(engine)
    session_factory = sessionmaker(bind=engine)

    snapshot_store = RawSnapshotStore(base_dir=tmp_path / "snapshots_partial")
    adapter = PartiallyCorruptAdapter()
    orchestrator = IngestionOrchestrator(
        adapter=adapter,
        snapshot_store=snapshot_store,
        session_factory=session_factory,
    )

    try:
        report = orchestrator.ingest("CORRUPT_TEST", date(2024, 1, 1), date(2024, 1, 4))

        assert report.status == IngestionStatus.PARTIAL
        assert report.fetched_count == 4
        assert report.accepted_count == 2
        assert report.rejected_count == 2
        assert report.persisted_count == 2
        assert len(report.rejected_records) == 2

        # Raw snapshot must still be archived for forensic investigation!
        assert Path(report.snapshot_path).exists()

        # Database must only contain the 2 valid rows
        with session_factory() as session:
            count = DailyBarRepository(session).count_bars("CORRUPT_TEST")
            assert count == 2
    finally:
        engine.dispose()


class FailingAdapter(BaseDataSourceAdapter):
    """Test adapter that raises an unexpected exception."""

    @property
    def provider_name(self) -> str:
        return "FAILING_ADAPTER"

    def get_supported_instruments(self) -> list[InstrumentMetadata]:
        return []

    def fetch_daily_bars(
        self, symbol: str, start_date: date, end_date: date, **kwargs: Any
    ) -> IngestionResult:
        raise IngestionError("Simulated provider upstream failure")


def test_adapter_failure_handling(tmp_path: Path):
    """Verify that adapter failures result in FAILED report and audit record."""
    db_file = tmp_path / "test_fail.db"
    engine = create_engine(f"sqlite:///{db_file}")
    Base.metadata.create_all(engine)
    session_factory = sessionmaker(bind=engine)

    snapshot_store = RawSnapshotStore(base_dir=tmp_path / "snapshots_fail")
    adapter = FailingAdapter()
    orchestrator = IngestionOrchestrator(
        adapter=adapter,
        snapshot_store=snapshot_store,
        session_factory=session_factory,
    )

    try:
        report = orchestrator.ingest("FAIL_SYM", date(2024, 1, 1), date(2024, 1, 5))

        assert report.status == IngestionStatus.FAILED
        assert report.fetched_count == 0
        assert report.persisted_count == 0
        assert "Simulated provider upstream failure" in (report.error_message or "")

        with session_factory() as session:
            audit = IngestionAuditRepository(session).get_audit(report.run_id)
            assert audit is not None
            assert audit.status == IngestionStatus.FAILED.value
    finally:
        engine.dispose()


def test_empty_query_handling(isolated_orchestrator):
    """Verify weekend/holiday query returns EMPTY status."""
    orchestrator, session_factory = isolated_orchestrator
    # Saturday to Sunday
    report = orchestrator.ingest("TCS", date(2024, 1, 6), date(2024, 1, 7))

    assert report.status == IngestionStatus.EMPTY
    assert report.fetched_count == 0
    assert report.persisted_count == 0


def test_invalid_input_parameters(isolated_orchestrator):
    """Verify input validation handles empty symbol and inverted dates."""
    orchestrator, _ = isolated_orchestrator

    # Inverted dates
    rep1 = orchestrator.ingest("TCS", date(2024, 5, 10), date(2024, 5, 1))
    assert rep1.status == IngestionStatus.FAILED
    assert "Invalid date range" in (rep1.error_message or "")

    # Empty symbol
    rep2 = orchestrator.ingest("   ", date(2024, 1, 1), date(2024, 1, 5))
    assert rep2.status == IngestionStatus.FAILED
    assert "Symbol cannot be empty" in (rep2.error_message or "")
