"""Unit tests for SMA and EMA trend indicators."""

import math

import numpy as np
import pandas as pd
import pytest

from niftylens.analytics.trend import (
    calculate_ema,
    calculate_sma,
    calculate_trend_indicators,
)


@pytest.fixture
def trend_prices_df():
    """Deterministic hand-calculated price fixture.
    Prices: [10, 11, 12, 13, 14, 15]
    """
    return pd.DataFrame(
        {
            "trade_date": [f"2024-01-0{i}" for i in range(1, 7)],
            "close": [10.0, 11.0, 12.0, 13.0, 14.0, 15.0],
        }
    )


def test_calculate_sma(trend_prices_df):
    # Window = 3
    # i=0: NaN
    # i=1: NaN
    # i=2: (10 + 11 + 12)/3 = 11.0
    # i=3: (11 + 12 + 13)/3 = 12.0
    # i=4: (12 + 13 + 14)/3 = 13.0
    # i=5: (13 + 14 + 15)/3 = 14.0
    sma3 = calculate_sma(trend_prices_df, window=3, price_column="close")
    assert len(sma3) == 6
    assert np.isnan(sma3.iloc[0])
    assert np.isnan(sma3.iloc[1])
    assert math.isclose(sma3.iloc[2], 11.0, abs_tol=1e-6)
    assert math.isclose(sma3.iloc[3], 12.0, abs_tol=1e-6)
    assert math.isclose(sma3.iloc[4], 13.0, abs_tol=1e-6)
    assert math.isclose(sma3.iloc[5], 14.0, abs_tol=1e-6)

    with pytest.raises(ValueError, match="must be positive"):
        calculate_sma(trend_prices_df, window=0)


def test_calculate_ema(trend_prices_df):
    # Span = 3 -> alpha = 2 / (3 + 1) = 0.5
    # Recurrence with adjust=False:
    # EMA_0 = 10.0
    # EMA_1 = 0.5 * 11.0 + 0.5 * 10.0 = 10.5
    # EMA_2 = 0.5 * 12.0 + 0.5 * 10.5 = 11.25
    # EMA_3 = 0.5 * 13.0 + 0.5 * 11.25 = 12.125
    # EMA_4 = 0.5 * 14.0 + 0.5 * 12.125 = 13.0625
    # EMA_5 = 0.5 * 15.0 + 0.5 * 13.0625 = 14.03125
    ema3 = calculate_ema(trend_prices_df, span=3, price_column="close")
    assert len(ema3) == 6
    assert math.isclose(ema3.iloc[0], 10.0, abs_tol=1e-6)
    assert math.isclose(ema3.iloc[1], 10.5, abs_tol=1e-6)
    assert math.isclose(ema3.iloc[2], 11.25, abs_tol=1e-6)
    assert math.isclose(ema3.iloc[3], 12.125, abs_tol=1e-6)
    assert math.isclose(ema3.iloc[4], 13.0625, abs_tol=1e-6)
    assert math.isclose(ema3.iloc[5], 14.03125, abs_tol=1e-6)

    with pytest.raises(ValueError, match="must be positive"):
        calculate_ema(trend_prices_df, span=0)


def test_calculate_trend_indicators_bundle(trend_prices_df):
    bundle = calculate_trend_indicators(
        trend_prices_df,
        sma_windows=[3, 5],
        ema_spans=[3],
        price_column="close",
    )
    assert "sma_3" in bundle.columns
    assert "sma_5" in bundle.columns
    assert "ema_3" in bundle.columns
    assert math.isclose(bundle["sma_3"].iloc[2], 11.0, abs_tol=1e-6)
    assert math.isclose(bundle["sma_5"].iloc[4], 12.0, abs_tol=1e-6)  # (10+11+12+13+14)/5 = 12.0
