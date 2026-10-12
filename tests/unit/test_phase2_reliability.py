"""Tests reviewing and verifying Phase 2 reliability edge cases."""

from datetime import UTC, date, datetime
from pathlib import Path
from unittest.mock import MagicMock, patch

import pandas as pd
import pytest

from niftylens.adapters.synthetic import SyntheticAdapter
from niftylens.common.exceptions import DataQualityError
from niftylens.common.types import IngestionResult, IngestionStatus
from niftylens.etl.normalizer import MarketDataNormalizer
from niftylens.etl.orchestrator import IngestionOrchestrator
from niftylens.storage.database import Base, create_db_engine, get_session_factory
from niftylens.storage.repository import DailyBarRepository, IngestionAuditRepository
from niftylens.storage.snapshot import RawSnapshotStore


def test_corrupted_snapshot_checksum_failure(tmp_path: Path):
    """Verify that a corrupted snapshot file fails checksum verification."""
    store = RawSnapshotStore(base_dir=tmp_path / "snapshots")
    result = IngestionResult(
        provider="SYNTHETIC",
        symbol="TCS",
        start_date=date(2024, 1, 1),
        end_date=date(2024, 1, 1),
        retrieved_at=datetime.now(UTC),
        status=IngestionStatus.SUCCESS,
        record_count=1,
        data=pd.DataFrame([{"symbol": "TCS", "trade_date": date(2024, 1, 1), "close": 3500.0}]),
        is_synthetic=True,
    )
    snapshot = store.save(result)

    # 1. Loading with correct checksum succeeds
    loaded = store.load(
        snapshot.metadata.file_path, expected_checksum=snapshot.metadata.sha256_checksum
    )
    assert not loaded.data.empty

    # 2. Corrupt file content on disk
    p = Path(snapshot.metadata.file_path)
    p.write_text('{"schema_version": "1.0", "corrupted": true}', encoding="utf-8")

    # 3. Loading with expected checksum raises DataQualityError
    with pytest.raises(DataQualityError) as exc:
        store.load(p, expected_checksum=snapshot.metadata.sha256_checksum)
    assert "checksum mismatch" in str(exc.value).lower()


def test_normalizer_rejects_duplicate_trade_dates():
    """Verify that normalizer rejects duplicate records for (symbol, trade_date)."""
    normalizer = MarketDataNormalizer()
    df_with_dups = pd.DataFrame(
        [
            {
                "symbol": "INFY",
                "trade_date": date(2024, 1, 1),
                "open": 100.0,
                "high": 105.0,
                "low": 95.0,
                "close": 100.0,
                "volume": 1000,
            },
            {
                "symbol": "INFY",
                "trade_date": date(2024, 1, 1),  # Duplicate date!
                "open": 101.0,
                "high": 106.0,
                "low": 96.0,
                "close": 101.0,
                "volume": 1100,
            },
        ]
    )
    with pytest.raises(DataQualityError) as exc:
        normalizer.normalize(df_with_dups)
    assert "duplicate" in str(exc.value).lower()


def test_raw_snapshot_retained_on_downstream_failure(tmp_path: Path):
    """Verify that raw snapshot is preserved even if downstream normalizer fails."""
    db_file = tmp_path / "test.db"
    engine = create_db_engine(f"sqlite:///{db_file}")
    Base.metadata.create_all(engine)
    session_factory = get_session_factory(engine)
    snapshot_store = RawSnapshotStore(base_dir=tmp_path / "snapshots")

    # Faulty adapter returns data with duplicate trade_date
    mock_adapter = MagicMock()
    mock_adapter.source_name = "FAULTY_ADAPTER"
    faulty_df = pd.DataFrame(
        [
            {
                "symbol": "TCS",
                "trade_date": date(2024, 1, 1),
                "open": 100.0,
                "high": 105.0,
                "low": 95.0,
                "close": 100.0,
                "volume": 1000,
            },
            {
                "symbol": "TCS",
                "trade_date": date(2024, 1, 1),
                "open": 101.0,
                "high": 106.0,
                "low": 96.0,
                "close": 101.0,
                "volume": 1100,
            },
        ]
    )
    result = IngestionResult(
        provider="FAULTY_ADAPTER",
        symbol="TCS",
        start_date=date(2024, 1, 1),
        end_date=date(2024, 1, 2),
        retrieved_at=datetime.now(UTC),
        status=IngestionStatus.SUCCESS,
        record_count=2,
        data=faulty_df,
        is_synthetic=True,
    )
    mock_adapter.fetch_daily_bars.return_value = result

    orchestrator = IngestionOrchestrator(
        adapter=mock_adapter,
        snapshot_store=snapshot_store,
        session_factory=session_factory,
    )

    report = orchestrator.ingest("TCS", date(2024, 1, 1), date(2024, 1, 2))
    # Ingestion fails due to data quality error
    assert report.status == IngestionStatus.FAILED
    assert report.snapshot_path is not None
    # Raw snapshot is still safely retained on disk
    assert Path(report.snapshot_path).exists()
    engine.dispose()


def test_persistence_succeeds_even_if_audit_fails(tmp_path: Path):
    """Verify that if bar persistence succeeds but final audit recording fails, error is logged safely."""
    db_file = tmp_path / "test.db"
    engine = create_db_engine(f"sqlite:///{db_file}")
    Base.metadata.create_all(engine)
    session_factory = get_session_factory(engine)
    snapshot_store = RawSnapshotStore(base_dir=tmp_path / "snapshots")

    adapter = SyntheticAdapter(seed=42)
    orchestrator = IngestionOrchestrator(
        adapter=adapter,
        snapshot_store=snapshot_store,
        session_factory=session_factory,
    )

    # Patch IngestionAuditRepository.record_audit to raise an exception
    with patch.object(
        IngestionAuditRepository, "record_audit", side_effect=Exception("Disk full on audit table")
    ):
        report = orchestrator.ingest("INFY", date(2024, 1, 1), date(2024, 1, 5))

    # Persistence succeeded
    assert report.persisted_count > 0
    assert report.status == IngestionStatus.SUCCESS

    # Verify bars exist in DB despite audit failure
    with session_factory() as session:
        repo = DailyBarRepository(session)
        bars = repo.get_bars_as_dataframe(symbol="INFY")
        assert len(bars) == report.persisted_count

    engine.dispose()


def test_snapshot_serialization_failure(tmp_path: Path):
    """Scenario 5: Verify orchestrator status and audit when snapshot serialization fails."""
    db_file = tmp_path / "test.db"
    engine = create_db_engine(f"sqlite:///{db_file}")
    Base.metadata.create_all(engine)
    session_factory = get_session_factory(engine)

    mock_snapshot_store = MagicMock()
    mock_snapshot_store.save.side_effect = Exception("Disk quota exceeded on snapshot mount")

    adapter = SyntheticAdapter(seed=42)
    orchestrator = IngestionOrchestrator(
        adapter=adapter,
        snapshot_store=mock_snapshot_store,
        session_factory=session_factory,
    )

    report = orchestrator.ingest("TCS", date(2024, 1, 1), date(2024, 1, 5))
    assert report.status == IngestionStatus.FAILED
    assert report.persisted_count == 0
    assert "Snapshot archival failure" in str(report.error_message)

    # Verify audit record reflects the failure
    with session_factory() as session:
        audit = IngestionAuditRepository(session).get_audit(report.run_id)
        assert audit is not None
        assert audit.status == IngestionStatus.FAILED.value

    engine.dispose()


def test_database_persistence_failure_retains_snapshot(tmp_path: Path):
    """Scenario 6: Persistence fails, but raw snapshot remains durably on disk."""
    db_file = tmp_path / "test.db"
    engine = create_db_engine(f"sqlite:///{db_file}")
    Base.metadata.create_all(engine)
    session_factory = get_session_factory(engine)
    snapshot_store = RawSnapshotStore(base_dir=tmp_path / "snapshots")

    adapter = SyntheticAdapter(seed=42)
    orchestrator = IngestionOrchestrator(
        adapter=adapter,
        snapshot_store=snapshot_store,
        session_factory=session_factory,
    )

    # Patch upsert_bars to fail
    with patch.object(
        DailyBarRepository,
        "upsert_bars",
        side_effect=Exception("Database lock acquisition timeout"),
    ):
        report = orchestrator.ingest("TCS", date(2024, 1, 1), date(2024, 1, 5))

    assert report.status == IngestionStatus.FAILED
    assert report.persisted_count == 0
    assert "Database persistence failure" in str(report.error_message)
    # Raw snapshot MUST still exist on disk!
    assert report.snapshot_path is not None
    assert Path(report.snapshot_path).exists()

    engine.dispose()


def test_conflicting_record_updates_existing_key(tmp_path: Path):
    """Scenario 10: Ingesting an updated price for existing (symbol, trade_date) key updates without duplication."""
    db_file = tmp_path / "test.db"
    engine = create_db_engine(f"sqlite:///{db_file}")
    Base.metadata.create_all(engine)
    session_factory = get_session_factory(engine)

    trade_date = date(2024, 1, 1)
    record1 = [
        {
            "symbol": "TCS",
            "trade_date": trade_date,
            "open": 100.0,
            "high": 105.0,
            "low": 95.0,
            "close": 100.0,
            "volume": 1000,
            "source": "MOCK",
            "retrieved_at": datetime.now(UTC),
        }
    ]

    with session_factory() as session:
        repo = DailyBarRepository(session)
        repo.upsert_bars(record1)
        session.commit()

    # Conflicting / revised record with updated close = 120.0
    record2 = [
        {
            "symbol": "TCS",
            "trade_date": trade_date,
            "open": 100.0,
            "high": 125.0,
            "low": 95.0,
            "close": 120.0,
            "volume": 1500,
            "source": "MOCK_REVISED",
            "retrieved_at": datetime.now(UTC),
        }
    ]

    with session_factory() as session:
        repo = DailyBarRepository(session)
        repo.upsert_bars(record2)
        session.commit()

    with session_factory() as session:
        repo = DailyBarRepository(session)
        bars = repo.get_bars_as_dataframe(symbol="TCS")
        # Invariant: exactly 1 row, updated close price
        assert len(bars) == 1
        assert bars.iloc[0]["close"] == 120.0
        assert bars.iloc[0]["source"] == "MOCK_REVISED"

    engine.dispose()


def test_snapshot_sanitization_nested_credentials():
    """Verify that secret sanitization covers deeply nested dicts and lists of credentials."""
    from niftylens.common.logger import sanitize_record

    raw_metadata = {
        "provider": "BROKER_FEED",
        "api_key": "topsecret123",
        "auth": {"token": "bearer-xyz", "expiry": "2026-12-31"},
        "headers": [
            {"authorization": "Bearer abc456", "content-type": "application/json"},
            {"client_secret": "shhh"},
        ],
    }

    sanitized = sanitize_record(raw_metadata)

    assert sanitized["api_key"] == "******"
    assert sanitized["auth"]["token"] == "******"
    assert sanitized["auth"]["expiry"] == "2026-12-31"
    assert sanitized["headers"][0]["authorization"] == "******"
    assert sanitized["headers"][0]["content-type"] == "application/json"
    assert sanitized["headers"][1]["client_secret"] == "******"
