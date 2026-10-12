"""Unit tests for market data normalization."""

from datetime import date

import pandas as pd
import pytest

from niftylens.common.exceptions import IngestionError
from niftylens.etl.normalizer import MarketDataNormalizer


def test_market_data_normalizer_success():
    """Verify normalizer cleans columns and validates canonical output."""
    raw_df = pd.DataFrame(
        [
            {
                "Symbol": "  infy  ",
                "Date": "2024-01-10",
                "Open": "1500.5",
                "High": 1520.0,
                "Low": 1495.0,
                "Close": "1510.25",
                "Volume": 1000000,
            }
        ]
    )

    clean_df = MarketDataNormalizer.normalize_daily_bars(raw_df, source_name="TEST_SRC")

    assert clean_df["symbol"].iloc[0] == "INFY"
    assert clean_df["trade_date"].iloc[0] == date(2024, 1, 10)
    assert clean_df["open"].iloc[0] == 1500.5
    assert clean_df["close"].iloc[0] == 1510.25
    assert clean_df["source"].iloc[0] == "TEST_SRC"


def test_market_data_normalizer_empty_dataframe():
    """Verify IngestionError when attempting to normalize an empty DataFrame."""
    with pytest.raises(IngestionError):
        MarketDataNormalizer.normalize_daily_bars(pd.DataFrame(), source_name="TEST")


def test_market_data_normalizer_missing_price_column():
    """Verify IngestionError when mandatory price column is absent."""
    raw_df = pd.DataFrame([{"symbol": "TCS", "trade_date": "2024-01-10", "open": 3800.0}])
    with pytest.raises(IngestionError) as exc_info:
        MarketDataNormalizer.normalize_daily_bars(raw_df, source_name="TEST")
    assert "Mandatory price column" in str(exc_info.value)
