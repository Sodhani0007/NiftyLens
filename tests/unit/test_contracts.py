"""Unit tests for canonical data contracts and validation rules."""

from datetime import UTC, date, datetime

import pandas as pd
import pytest
from pydantic import ValidationError

from niftylens.common.exceptions import DataQualityError
from niftylens.etl.contracts import CanonicalDailyBar, validate_canonical_dataframe


def test_canonical_daily_bar_valid():
    """Verify valid bar parameters successfully instantiate CanonicalDailyBar."""
    bar = CanonicalDailyBar(
        symbol="RELIANCE",
        trade_date=date(2024, 1, 15),
        open=2500.0,
        high=2550.0,
        low=2480.0,
        close=2520.0,
        volume=1500000,
        source="TEST",
        retrieved_at=datetime.now(UTC),
    )
    assert bar.symbol == "RELIANCE"
    assert bar.high == 2550.0


def test_canonical_daily_bar_high_less_than_open():
    """Verify validation error when high < open."""
    with pytest.raises(ValidationError):
        CanonicalDailyBar(
            symbol="TCS",
            trade_date=date(2024, 1, 15),
            open=3800.0,
            high=3750.0,  # Invalid: high < open
            low=3700.0,
            close=3720.0,
            volume=500000,
            source="TEST",
            retrieved_at=datetime.now(UTC),
        )


def test_canonical_daily_bar_low_greater_than_close():
    """Verify validation error when low > close."""
    with pytest.raises(ValidationError):
        CanonicalDailyBar(
            symbol="INFY",
            trade_date=date(2024, 1, 15),
            open=1500.0,
            high=1550.0,
            low=1520.0,  # Invalid: low > close
            close=1510.0,
            volume=800000,
            source="TEST",
            retrieved_at=datetime.now(UTC),
        )


def test_validate_canonical_dataframe_valid():
    """Verify validate_canonical_dataframe succeeds on valid input."""
    df = pd.DataFrame(
        [
            {
                "symbol": "TCS",
                "trade_date": date(2024, 1, 15),
                "open": 3800.0,
                "high": 3850.0,
                "low": 3780.0,
                "close": 3820.0,
                "volume": 200000,
                "source": "SYNTHETIC",
                "retrieved_at": datetime.now(UTC),
            }
        ]
    )
    validate_canonical_dataframe(df)  # Should not raise


def test_validate_canonical_dataframe_missing_column():
    """Verify DataQualityError is raised when mandatory column is missing."""
    df = pd.DataFrame(
        [
            {
                "symbol": "TCS",
                "trade_date": date(2024, 1, 15),
                "open": 3800.0,
                "high": 3850.0,
                # Missing 'low'
                "close": 3820.0,
                "volume": 200000,
                "source": "SYNTHETIC",
                "retrieved_at": datetime.now(UTC),
            }
        ]
    )
    with pytest.raises(DataQualityError) as exc_info:
        validate_canonical_dataframe(df)
    assert "missing required canonical columns" in str(exc_info.value)


def test_validate_canonical_dataframe_null_values():
    """Verify DataQualityError when null values exist in mandatory column."""
    df = pd.DataFrame(
        [
            {
                "symbol": "TCS",
                "trade_date": date(2024, 1, 15),
                "open": 3800.0,
                "high": 3850.0,
                "low": None,  # Null
                "close": 3820.0,
                "volume": 200000,
                "source": "SYNTHETIC",
                "retrieved_at": datetime.now(UTC),
            }
        ]
    )
    with pytest.raises(DataQualityError) as exc_info:
        validate_canonical_dataframe(df)
    assert "Null values detected" in str(exc_info.value)


def test_validate_canonical_dataframe_price_invariant():
    """Verify DataQualityError when high < max(open, close)."""
    df = pd.DataFrame(
        [
            {
                "symbol": "TCS",
                "trade_date": date(2024, 1, 15),
                "open": 3800.0,
                "high": 3790.0,  # Invalid: high < open
                "low": 3750.0,
                "close": 3780.0,
                "volume": 200000,
                "source": "SYNTHETIC",
                "retrieved_at": datetime.now(UTC),
            }
        ]
    )
    with pytest.raises(DataQualityError) as exc_info:
        validate_canonical_dataframe(df)
    assert "High price invariant violated" in str(exc_info.value)
