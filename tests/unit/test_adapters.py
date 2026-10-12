"""Unit tests for market data adapters, synthetic generator, and factory."""

from datetime import UTC, date, datetime

import pandas as pd
import pytest

from niftylens.adapters.factory import AdapterFactory
from niftylens.adapters.synthetic import SyntheticAdapter
from niftylens.common.exceptions import IngestionError, ProviderNotFoundError
from niftylens.common.types import IngestionStatus
from niftylens.etl.contracts import CANONICAL_COLUMNS


def test_synthetic_adapter_determinism():
    """Verify that identical seed, symbol, and date range produces identical data."""
    adapter = SyntheticAdapter(seed=100)
    start_date = date(2024, 1, 1)
    end_date = date(2024, 1, 31)
    fixed_ts = datetime(2024, 1, 31, 15, 30, tzinfo=UTC)

    res1 = adapter.fetch_daily_bars("TCS", start_date, end_date, seed=42, retrieved_at=fixed_ts)
    res2 = adapter.fetch_daily_bars("TCS", start_date, end_date, seed=42, retrieved_at=fixed_ts)

    assert res1.status == IngestionStatus.SUCCESS
    assert res2.status == IngestionStatus.SUCCESS
    assert res1.record_count == res2.record_count
    pd.testing.assert_frame_equal(res1.data, res2.data)


def test_synthetic_adapter_seed_variance():
    """Verify that different seeds produce different price paths."""
    adapter = SyntheticAdapter()
    start_date = date(2024, 1, 1)
    end_date = date(2024, 1, 31)

    res1 = adapter.fetch_daily_bars("INFY", start_date, end_date, seed=1)
    res2 = adapter.fetch_daily_bars("INFY", start_date, end_date, seed=2)

    assert not res1.data["close"].equals(res2.data["close"])


def test_synthetic_adapter_output_structure():
    """Verify that synthetic output DataFrame adheres to canonical structure."""
    adapter = SyntheticAdapter(seed=42)
    start_date = date(2024, 2, 1)
    end_date = date(2024, 2, 28)

    result = adapter.fetch_daily_bars("RELIANCE", start_date, end_date)

    assert result.is_synthetic is True
    assert result.provider == "SYNTHETIC"
    assert result.symbol == "RELIANCE"
    assert result.status == IngestionStatus.SUCCESS
    assert result.record_count > 0

    df = result.data
    for col in CANONICAL_COLUMNS:
        assert col in df.columns

    # Verify bar invariant checks
    assert (df["high"] >= df["open"]).all()
    assert (df["high"] >= df["close"]).all()
    assert (df["low"] <= df["open"]).all()
    assert (df["low"] <= df["close"]).all()
    assert (df["low"] > 0).all()
    assert (df["volume"] >= 0).all()


def test_invalid_date_range_handling():
    """Verify IngestionError is raised when start_date is after end_date."""
    adapter = SyntheticAdapter()
    with pytest.raises(IngestionError) as exc_info:
        adapter.fetch_daily_bars("TCS", date(2024, 5, 10), date(2024, 5, 1))
    assert "Invalid date range" in str(exc_info.value)


def test_weekend_only_date_range_handling():
    """Verify that a weekend-only query returns EMPTY status with zero records."""
    adapter = SyntheticAdapter()
    # 2024-01-06 is Saturday, 2024-01-07 is Sunday
    result = adapter.fetch_daily_bars("TCS", date(2024, 1, 6), date(2024, 1, 7))

    assert result.status == IngestionStatus.EMPTY
    assert result.record_count == 0
    assert result.data.empty


def test_supported_instruments_discovery():
    """Verify get_supported_instruments returns valid metadata list."""
    adapter = SyntheticAdapter()
    instruments = adapter.get_supported_instruments()

    assert len(instruments) >= 5
    symbols = [inst.symbol for inst in instruments]
    assert "RELIANCE" in symbols
    assert "TCS" in symbols


def test_adapter_factory():
    """Verify factory returns appropriate adapter and rejects unknown provider."""
    adapter = AdapterFactory.get_adapter("SYNTHETIC")
    assert isinstance(adapter, SyntheticAdapter)

    with pytest.raises(ProviderNotFoundError) as exc_info:
        AdapterFactory.get_adapter("UNREGISTERED_PROVIDER")
    assert "not registered" in str(exc_info.value)
