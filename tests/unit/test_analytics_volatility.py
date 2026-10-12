"""Unit tests for ATR and Bollinger Bands volatility indicators."""

import math

import numpy as np
import pandas as pd
import pytest

from niftylens.analytics.volatility import calculate_atr, calculate_bollinger_bands


def test_calculate_atr_hand_calculated():
    # Day 0: H=12, L=10, C=11 -> TR_0 = 2.0
    # Day 1: H=15, L=11, C=14, prev_C=11 -> TR_1 = max(4, 4, 0) = 4.0
    #        period=2: ATR_1 = (2.0 + 4.0)/2 = 3.0
    # Day 2: H=16, L=13, C=15, prev_C=14 -> TR_2 = max(3, 2, 1) = 3.0
    #        ATR_2 = (3.0 * 1 + 3.0)/2 = 3.0
    df = pd.DataFrame(
        {
            "trade_date": ["2024-01-01", "2024-01-02", "2024-01-03"],
            "open": [10.5, 12.0, 14.0],
            "high": [12.0, 15.0, 16.0],
            "low": [10.0, 11.0, 13.0],
            "close": [11.0, 14.0, 15.0],
            "volume": [100.0, 100.0, 100.0],
        }
    )
    atr = calculate_atr(df, period=2)
    assert len(atr) == 3
    assert np.isnan(atr.iloc[0])
    assert math.isclose(atr.iloc[1], 3.0, abs_tol=1e-6)
    assert math.isclose(atr.iloc[2], 3.0, abs_tol=1e-6)

    with pytest.raises(ValueError, match="must be positive"):
        calculate_atr(df, period=0)


def test_calculate_bollinger_bands_hand_calculated():
    # 3 sessions, window=2, num_std=2.0
    # Day 0: P=10.0
    # Day 1: P=12.0
    #   window=2: mean=(10+12)/2 = 11.0
    #   diffs: [-1, +1], sum sq = 2.0, sample variance (ddof=1) = 2.0 / 1 = 2.0
    #   sample std = sqrt(2.0) = 1.41421356
    #   Upper = 11.0 + 2 * sqrt(2.0) = 13.828427
    #   Lower = 11.0 - 2 * sqrt(2.0) = 8.1715728
    #   Bandwidth = (Upper - Lower)/Middle = 4 * sqrt(2) / 11.0
    #   %B = (12.0 - Lower) / (Upper - Lower)
    df = pd.DataFrame(
        {
            "trade_date": ["2024-01-01", "2024-01-02", "2024-01-03"],
            "close": [10.0, 12.0, 14.0],
        }
    )
    bb = calculate_bollinger_bands(df, window=2, num_std=2.0, price_column="close", ddof=1)
    assert list(bb.columns) == ["bb_middle", "bb_upper", "bb_lower", "bb_bandwidth", "bb_percent_b"]
    assert np.isnan(bb["bb_middle"].iloc[0])

    expected_middle = 11.0
    expected_std = math.sqrt(2.0)
    expected_upper = 11.0 + 2.0 * expected_std
    expected_lower = 11.0 - 2.0 * expected_std
    expected_bw = (expected_upper - expected_lower) / expected_middle
    expected_pb = (12.0 - expected_lower) / (expected_upper - expected_lower)

    assert math.isclose(bb["bb_middle"].iloc[1], expected_middle, abs_tol=1e-6)
    assert math.isclose(bb["bb_upper"].iloc[1], expected_upper, abs_tol=1e-6)
    assert math.isclose(bb["bb_lower"].iloc[1], expected_lower, abs_tol=1e-6)
    assert math.isclose(bb["bb_bandwidth"].iloc[1], expected_bw, abs_tol=1e-6)
    assert math.isclose(bb["bb_percent_b"].iloc[1], expected_pb, abs_tol=1e-6)


def test_calculate_bollinger_bands_flat_prices():
    # Constant prices -> zero standard deviation
    df = pd.DataFrame(
        {
            "trade_date": [f"2024-01-0{i}" for i in range(1, 5)],
            "close": [100.0, 100.0, 100.0, 100.0],
        }
    )
    bb = calculate_bollinger_bands(df, window=2, num_std=2.0)
    # Bandwidth should be 0.0, %B should fall back to 0.5 without ZeroDivisionError
    assert math.isclose(bb["bb_bandwidth"].iloc[1], 0.0, abs_tol=1e-6)
    assert math.isclose(bb["bb_percent_b"].iloc[1], 0.5, abs_tol=1e-6)


def test_calculate_bollinger_bands_invalid_params():
    df = pd.DataFrame(
        {
            "trade_date": ["2024-01-01", "2024-01-02"],
            "close": [10.0, 12.0],
        }
    )
    with pytest.raises(ValueError, match="window must be >= 2"):
        calculate_bollinger_bands(df, window=1)

    with pytest.raises(ValueError, match="num_std multiplier must be positive"):
        calculate_bollinger_bands(df, window=2, num_std=-1.0)
