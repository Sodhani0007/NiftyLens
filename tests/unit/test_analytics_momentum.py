"""Unit tests for RSI and MACD momentum indicators."""

import math

import numpy as np
import pandas as pd
import pytest

from niftylens.analytics.momentum import calculate_macd, calculate_rsi


def test_calculate_rsi_hand_calculated():
    # 4 prices, period=2
    # P: [10, 12, 11, 14]
    df = pd.DataFrame(
        {
            "trade_date": ["2024-01-01", "2024-01-02", "2024-01-03", "2024-01-04"],
            "close": [10.0, 12.0, 11.0, 14.0],
        }
    )
    rsi = calculate_rsi(df, period=2, price_column="close")
    assert len(rsi) == 4
    # Warm-up: index 0 and 1 are NaN
    assert np.isnan(rsi.iloc[0])
    assert np.isnan(rsi.iloc[1])

    # Index 2:
    # gains: [2, 0], losses: [0, 1] -> avg_gain = 1.0, avg_loss = 0.5 -> RS = 2.0 -> RSI = 100 - 100/3 = 66.666667
    assert math.isclose(rsi.iloc[2], 100.0 - (100.0 / 3.0), abs_tol=1e-5)

    # Index 3:
    # gain=3, loss=0 -> avg_gain = (1.0*1 + 3)/2 = 2.0, avg_loss = (0.5*1 + 0)/2 = 0.25 -> RS = 8.0 -> RSI = 100 - 100/9 = 88.888889
    assert math.isclose(rsi.iloc[3], 100.0 - (100.0 / 9.0), abs_tol=1e-5)


def test_calculate_rsi_sustained_gains():
    # Strictly increasing prices
    df = pd.DataFrame(
        {
            "trade_date": [f"2024-01-0{i}" for i in range(1, 6)],
            "close": [10.0, 11.0, 12.0, 13.0, 14.0],
        }
    )
    rsi = calculate_rsi(df, period=2, price_column="close")
    assert math.isclose(rsi.iloc[2], 100.0, abs_tol=1e-6)
    assert math.isclose(rsi.iloc[3], 100.0, abs_tol=1e-6)
    assert math.isclose(rsi.iloc[4], 100.0, abs_tol=1e-6)


def test_calculate_rsi_sustained_losses():
    # Strictly decreasing prices
    df = pd.DataFrame(
        {
            "trade_date": [f"2024-01-0{i}" for i in range(1, 6)],
            "close": [14.0, 13.0, 12.0, 11.0, 10.0],
        }
    )
    rsi = calculate_rsi(df, period=2, price_column="close")
    assert math.isclose(rsi.iloc[2], 0.0, abs_tol=1e-6)
    assert math.isclose(rsi.iloc[3], 0.0, abs_tol=1e-6)
    assert math.isclose(rsi.iloc[4], 0.0, abs_tol=1e-6)


def test_calculate_rsi_flat_prices():
    # Constant prices
    df = pd.DataFrame(
        {
            "trade_date": [f"2024-01-0{i}" for i in range(1, 6)],
            "close": [10.0, 10.0, 10.0, 10.0, 10.0],
        }
    )
    rsi = calculate_rsi(df, period=2, price_column="close")
    assert math.isclose(rsi.iloc[2], 50.0, abs_tol=1e-6)
    assert math.isclose(rsi.iloc[3], 50.0, abs_tol=1e-6)
    assert math.isclose(rsi.iloc[4], 50.0, abs_tol=1e-6)


def test_calculate_rsi_invalid_period():
    df = pd.DataFrame(
        {
            "trade_date": ["2024-01-01", "2024-01-02", "2024-01-03"],
            "close": [10.0, 11.0, 12.0],
        }
    )
    with pytest.raises(ValueError, match="must be positive"):
        calculate_rsi(df, period=0)


def test_calculate_macd_structure_and_values():
    df = pd.DataFrame(
        {
            "trade_date": [f"2024-01-{i:02d}" for i in range(1, 11)],
            "close": [10.0, 11.0, 12.0, 13.0, 14.0, 15.0, 16.0, 17.0, 18.0, 19.0],
        }
    )
    macd = calculate_macd(df, fast_period=2, slow_period=4, signal_period=2, price_column="close")
    assert list(macd.columns) == ["macd_line", "signal_line", "macd_histogram"]
    assert len(macd) == 10

    # Relationship assertion: histogram == macd_line - signal_line
    for i in range(len(macd)):
        assert math.isclose(
            macd["macd_histogram"].iloc[i],
            macd["macd_line"].iloc[i] - macd["signal_line"].iloc[i],
            abs_tol=1e-6,
        )


def test_calculate_macd_invalid_parameters():
    df = pd.DataFrame(
        {
            "trade_date": ["2024-01-01", "2024-01-02", "2024-01-03", "2024-01-04"],
            "close": [10.0, 11.0, 12.0, 13.0],
        }
    )
    with pytest.raises(ValueError, match="must be strictly less than slow_period"):
        calculate_macd(df, fast_period=10, slow_period=5)

    with pytest.raises(ValueError, match="signal_period must be positive"):
        calculate_macd(df, fast_period=2, slow_period=5, signal_period=0)
