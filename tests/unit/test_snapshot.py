"""Unit tests for raw snapshot archival storage and checksum verification."""

from datetime import UTC, date, datetime
from pathlib import Path

import pandas as pd
import pytest

from niftylens.adapters.synthetic import SyntheticAdapter
from niftylens.common.exceptions import IngestionError
from niftylens.common.types import IngestionResult, IngestionStatus
from niftylens.storage.snapshot import RawSnapshotStore


@pytest.fixture
def temp_snapshot_store(tmp_path: Path) -> RawSnapshotStore:
    """Fixture providing an isolated snapshot store in a temporary directory."""
    return RawSnapshotStore(base_dir=tmp_path / "raw_snapshots")


def test_snapshot_creation_and_deserialization(temp_snapshot_store: RawSnapshotStore):
    """Verify raw snapshot serialization and deserialization preserves all fields."""
    adapter = SyntheticAdapter(seed=42)
    start_date = date(2024, 1, 1)
    end_date = date(2024, 1, 10)
    ingest_result = adapter.fetch_daily_bars("TCS", start_date, end_date)

    # 1. Save snapshot
    snapshot = temp_snapshot_store.save(ingest_result)

    assert snapshot.metadata.symbol == "TCS"
    assert snapshot.metadata.provider == "SYNTHETIC"
    assert snapshot.metadata.is_synthetic is True
    assert snapshot.metadata.record_count == ingest_result.record_count
    assert Path(snapshot.metadata.file_path).exists()
    assert len(snapshot.metadata.sha256_checksum) == 64

    # 2. Load snapshot
    loaded = temp_snapshot_store.load(snapshot.metadata.file_path)

    assert loaded.metadata.snapshot_id == snapshot.metadata.snapshot_id
    assert loaded.metadata.record_count == snapshot.metadata.record_count
    assert loaded.metadata.sha256_checksum == snapshot.metadata.sha256_checksum
    assert len(loaded.data) == len(snapshot.data)
    assert set(loaded.data.columns) == set(snapshot.data.columns)

    # Convert to IngestionResult
    reconstructed_result = loaded.to_ingestion_result()
    assert reconstructed_result.symbol == "TCS"
    assert reconstructed_result.status == IngestionStatus.SUCCESS
    assert reconstructed_result.record_count == ingest_result.record_count


def test_snapshot_checksum_verification(temp_snapshot_store: RawSnapshotStore):
    """Verify SHA-256 checksum validation and detection of tampered files."""
    adapter = SyntheticAdapter(seed=99)
    result = adapter.fetch_daily_bars("INFY", date(2024, 2, 1), date(2024, 2, 5))

    snapshot = temp_snapshot_store.save(result)
    file_path = Path(snapshot.metadata.file_path)

    # Checksum matches
    assert temp_snapshot_store.verify_checksum(file_path, snapshot.metadata.sha256_checksum) is True

    # Tamper with file
    tampered_bytes = file_path.read_bytes() + b"\n// tampered comment"
    file_path.write_bytes(tampered_bytes)

    # Verification must fail
    assert (
        temp_snapshot_store.verify_checksum(file_path, snapshot.metadata.sha256_checksum) is False
    )


def test_unique_snapshot_naming(temp_snapshot_store: RawSnapshotStore):
    """Verify that multiple snapshots for the same parameters generate unique filenames."""
    adapter = SyntheticAdapter(seed=12)
    start_date = date(2024, 3, 1)
    end_date = date(2024, 3, 5)

    snap1 = temp_snapshot_store.save(adapter.fetch_daily_bars("HDFCBANK", start_date, end_date))
    snap2 = temp_snapshot_store.save(adapter.fetch_daily_bars("HDFCBANK", start_date, end_date))

    assert snap1.metadata.snapshot_id != snap2.metadata.snapshot_id
    assert snap1.metadata.file_path != snap2.metadata.file_path
    assert Path(snap1.metadata.file_path).exists()
    assert Path(snap2.metadata.file_path).exists()


def test_secret_free_snapshot_metadata(temp_snapshot_store: RawSnapshotStore):
    """Verify that sensitive keys in metadata are redacted prior to snapshot serialization."""
    df = pd.DataFrame([{"symbol": "TCS", "trade_date": "2024-01-01", "close": 3500.0}])
    result = IngestionResult(
        provider="MOCK_PROVIDER",
        symbol="TCS",
        start_date=date(2024, 1, 1),
        end_date=date(2024, 1, 1),
        retrieved_at=datetime.now(UTC),
        status=IngestionStatus.SUCCESS,
        record_count=1,
        data=df,
        metadata={
            "api_key": "live_secret_key_12345",
            "password": "super_secret_db_password",
            "safe_param": "benchmark_nifty50",
        },
    )

    snapshot = temp_snapshot_store.save(result)
    raw_content = Path(snapshot.metadata.file_path).read_text(encoding="utf-8")

    assert "live_secret_key_12345" not in raw_content
    assert "super_secret_db_password" not in raw_content
    assert "******" in raw_content
    assert "benchmark_nifty50" in raw_content


def test_snapshot_load_non_existent_file(temp_snapshot_store: RawSnapshotStore):
    """Verify IngestionError when loading non-existent snapshot."""
    with pytest.raises(IngestionError) as exc_info:
        temp_snapshot_store.load("non_existent_snapshot.json")
    assert "Snapshot file not found" in str(exc_info.value)
