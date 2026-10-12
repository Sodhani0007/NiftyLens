"""Unit tests for financial analytics input validation contracts."""

from datetime import date

import numpy as np
import pandas as pd
import pytest

from niftylens.analytics.contracts import (
    InsufficientDataError,
    validate_analytics_input,
)
from niftylens.common.exceptions import DataQualityError


def test_validate_analytics_input_valid():
    df = pd.DataFrame(
        {
            "trade_date": ["2024-01-01", "2024-01-02", "2024-01-03"],
            "close": [100.0, 105.0, 102.0],
        }
    )
    validated = validate_analytics_input(df, price_column="close", min_observations=2)
    assert len(validated) == 3
    assert list(validated.columns) == ["trade_date", "close"]
    assert validated["trade_date"].iloc[0] == date(2024, 1, 1)
    assert validated["trade_date"].iloc[2] == date(2024, 1, 3)


def test_validate_analytics_input_immutability():
    df = pd.DataFrame(
        {
            "trade_date": ["2024-01-03", "2024-01-01", "2024-01-02"],
            "close": [102.0, 100.0, 105.0],
        }
    )
    original_dates = df["trade_date"].tolist()
    validated = validate_analytics_input(df, price_column="close")

    # Original DataFrame must NOT be modified
    assert df["trade_date"].tolist() == original_dates
    # Validated output must be sorted chronologically
    assert validated["trade_date"].tolist() == [
        date(2024, 1, 1),
        date(2024, 1, 2),
        date(2024, 1, 3),
    ]


def test_validate_analytics_input_empty_or_none():
    with pytest.raises(DataQualityError, match="cannot be None"):
        validate_analytics_input(None)

    with pytest.raises(DataQualityError, match="is empty"):
        validate_analytics_input(pd.DataFrame())


def test_validate_analytics_input_missing_columns():
    df = pd.DataFrame(
        {
            "trade_date": ["2024-01-01", "2024-01-02"],
        }
    )
    with pytest.raises(DataQualityError, match="Missing required analytics columns"):
        validate_analytics_input(df, price_column="close")

    # Require OHLCV
    df_with_close = pd.DataFrame(
        {
            "trade_date": ["2024-01-01", "2024-01-02"],
            "close": [100.0, 105.0],
        }
    )
    with pytest.raises(DataQualityError, match="Missing required analytics columns"):
        validate_analytics_input(df_with_close, price_column="close", require_ohlcv=True)


def test_validate_analytics_input_duplicate_dates():
    df = pd.DataFrame(
        {
            "trade_date": ["2024-01-01", "2024-01-02", "2024-01-02"],
            "close": [100.0, 105.0, 106.0],
        }
    )
    with pytest.raises(DataQualityError, match="Duplicate trade dates detected"):
        validate_analytics_input(df, price_column="close")


def test_validate_analytics_input_non_numeric_and_nan():
    df = pd.DataFrame(
        {
            "trade_date": ["2024-01-01", "2024-01-02"],
            "close": ["invalid", 105.0],
        }
    )
    with pytest.raises(DataQualityError, match="Non-numeric or NaN values"):
        validate_analytics_input(df, price_column="close")

    df_nan = pd.DataFrame(
        {
            "trade_date": ["2024-01-01", "2024-01-02"],
            "close": [np.nan, 105.0],
        }
    )
    with pytest.raises(DataQualityError, match="Non-numeric or NaN values"):
        validate_analytics_input(df_nan, price_column="close")


def test_validate_analytics_input_non_finite():
    df = pd.DataFrame(
        {
            "trade_date": ["2024-01-01", "2024-01-02"],
            "close": [np.inf, 105.0],
        }
    )
    with pytest.raises(DataQualityError, match="Non-finite values"):
        validate_analytics_input(df, price_column="close")


def test_validate_analytics_input_non_positive_prices():
    df_zero = pd.DataFrame(
        {
            "trade_date": ["2024-01-01", "2024-01-02"],
            "close": [0.0, 105.0],
        }
    )
    with pytest.raises(DataQualityError, match="Non-positive price values"):
        validate_analytics_input(df_zero, price_column="close")

    df_neg = pd.DataFrame(
        {
            "trade_date": ["2024-01-01", "2024-01-02"],
            "close": [-10.0, 105.0],
        }
    )
    with pytest.raises(DataQualityError, match="Non-positive price values"):
        validate_analytics_input(df_neg, price_column="close")


def test_validate_analytics_input_negative_volume():
    df = pd.DataFrame(
        {
            "trade_date": ["2024-01-01", "2024-01-02"],
            "open": [100.0, 105.0],
            "high": [105.0, 110.0],
            "low": [98.0, 102.0],
            "close": [102.0, 108.0],
            "volume": [1000.0, -50.0],
        }
    )
    with pytest.raises(DataQualityError, match="Negative volume observations"):
        validate_analytics_input(df, require_ohlcv=True)


def test_validate_analytics_input_min_observations():
    df = pd.DataFrame(
        {
            "trade_date": ["2024-01-01", "2024-01-02"],
            "close": [100.0, 105.0],
        }
    )
    with pytest.raises(InsufficientDataError, match="requires at least 5 observations"):
        validate_analytics_input(df, min_observations=5)
