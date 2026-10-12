"""Unit tests for returns, performance measurement, and drawdown metrics."""

import math

import numpy as np
import pandas as pd
import pytest

from niftylens.analytics.contracts import InsufficientDataError
from niftylens.analytics.returns import (
    calculate_annualized_volatility,
    calculate_cumulative_returns,
    calculate_daily_log_returns,
    calculate_daily_simple_returns,
    calculate_drawdown_series,
    calculate_max_drawdown,
    calculate_rolling_period_returns,
    calculate_total_period_return,
)


@pytest.fixture
def sample_prices_df():
    """Deterministic hand-calculated price fixture.

    Day 0: 100.0
    Day 1: 105.0 (+5.0%)
    Day 2: 94.5  (-10.0%)
    Day 3: 113.4 (+20.0%)
    Day 4: 113.4 (0.0%)
    """
    return pd.DataFrame(
        {
            "trade_date": ["2024-01-01", "2024-01-02", "2024-01-03", "2024-01-04", "2024-01-05"],
            "close": [100.0, 105.0, 94.5, 113.4, 113.4],
        }
    )


def test_calculate_daily_simple_returns(sample_prices_df):
    returns = calculate_daily_simple_returns(sample_prices_df, price_column="close")
    assert len(returns) == 5
    assert np.isnan(returns.iloc[0])
    assert math.isclose(returns.iloc[1], 0.05, abs_tol=1e-6)
    assert math.isclose(returns.iloc[2], -0.10, abs_tol=1e-6)
    assert math.isclose(returns.iloc[3], 0.20, abs_tol=1e-6)
    assert math.isclose(returns.iloc[4], 0.00, abs_tol=1e-6)


def test_calculate_daily_log_returns(sample_prices_df):
    log_returns = calculate_daily_log_returns(sample_prices_df, price_column="close")
    assert len(log_returns) == 5
    assert np.isnan(log_returns.iloc[0])
    assert math.isclose(log_returns.iloc[1], math.log(105.0 / 100.0), abs_tol=1e-6)
    assert math.isclose(log_returns.iloc[2], math.log(94.5 / 105.0), abs_tol=1e-6)
    assert math.isclose(log_returns.iloc[3], math.log(113.4 / 94.5), abs_tol=1e-6)
    assert math.isclose(log_returns.iloc[4], 0.0, abs_tol=1e-6)

    # Property: Sum of log returns equals log(P_end / P_start)
    assert math.isclose(log_returns.dropna().sum(), math.log(113.4 / 100.0), abs_tol=1e-6)


def test_calculate_cumulative_returns(sample_prices_df):
    cum_returns = calculate_cumulative_returns(sample_prices_df, price_column="close")
    assert len(cum_returns) == 5
    assert math.isclose(cum_returns.iloc[0], 0.0, abs_tol=1e-6)
    assert math.isclose(cum_returns.iloc[1], 0.05, abs_tol=1e-6)
    assert math.isclose(cum_returns.iloc[2], -0.055, abs_tol=1e-6)  # 94.5/100 - 1 = -0.055
    assert math.isclose(cum_returns.iloc[3], 0.134, abs_tol=1e-6)  # 113.4/100 - 1 = 0.134
    assert math.isclose(cum_returns.iloc[4], 0.134, abs_tol=1e-6)


def test_calculate_rolling_period_returns(sample_prices_df):
    # 2-day rolling returns: (P_t - P_{t-2}) / P_{t-2}
    rolling_2d = calculate_rolling_period_returns(sample_prices_df, window=2, price_column="close")
    assert len(rolling_2d) == 5
    assert np.isnan(rolling_2d.iloc[0])
    assert np.isnan(rolling_2d.iloc[1])
    assert math.isclose(rolling_2d.iloc[2], (94.5 - 100.0) / 100.0, abs_tol=1e-6)  # -0.055
    assert math.isclose(rolling_2d.iloc[3], (113.4 - 105.0) / 105.0, abs_tol=1e-6)  # 0.08
    assert math.isclose(rolling_2d.iloc[4], (113.4 - 94.5) / 94.5, abs_tol=1e-6)  # 0.20

    with pytest.raises(ValueError, match="must be positive"):
        calculate_rolling_period_returns(sample_prices_df, window=0)


def test_calculate_total_period_return(sample_prices_df):
    total_ret = calculate_total_period_return(sample_prices_df, price_column="close")
    assert math.isclose(total_ret, (113.4 - 100.0) / 100.0, abs_tol=1e-6)


def test_calculate_annualized_volatility(sample_prices_df):
    # Daily returns: [0.05, -0.10, 0.20, 0.00]
    # mean = 0.0375
    # deviations: [0.0125, -0.1375, 0.1625, -0.0375]
    # sum squared dev = 0.00015625 + 0.01890625 + 0.02640625 + 0.00140625 = 0.046875
    # sample variance (ddof=1) = 0.046875 / 3 = 0.015625
    # sample std = sqrt(0.015625) = 0.125
    # annualized vol (252) = 0.125 * sqrt(252) = 0.125 * 15.874507866387544 = 1.98431348
    ann_vol = calculate_annualized_volatility(
        sample_prices_df, price_column="close", annualization_factor=252.0
    )
    assert math.isclose(ann_vol, 0.125 * math.sqrt(252.0), abs_tol=1e-6)


def test_calculate_drawdown_series_and_max_drawdown(sample_prices_df):
    # Day 0: P=100.0, Peak=100.0, DD=0.0
    # Day 1: P=105.0, Peak=105.0, DD=0.0
    # Day 2: P=94.5, Peak=105.0, DD=(94.5 - 105.0)/105.0 = -0.10 (-10%)
    # Day 3: P=113.4, Peak=113.4, DD=0.0
    # Day 4: P=113.4, Peak=113.4, DD=0.0
    dd_df = calculate_drawdown_series(sample_prices_df, price_column="close")
    assert len(dd_df) == 5
    assert list(dd_df.columns) == ["trade_date", "price", "peak", "drawdown"]
    assert math.isclose(dd_df["peak"].iloc[0], 100.0)
    assert math.isclose(dd_df["peak"].iloc[1], 105.0)
    assert math.isclose(dd_df["peak"].iloc[2], 105.0)
    assert math.isclose(dd_df["peak"].iloc[3], 113.4)
    assert math.isclose(dd_df["drawdown"].iloc[2], -0.10, abs_tol=1e-6)
    assert math.isclose(dd_df["drawdown"].iloc[3], 0.0, abs_tol=1e-6)

    mdd = calculate_max_drawdown(sample_prices_df, price_column="close")
    assert math.isclose(mdd, -0.10, abs_tol=1e-6)


def test_insufficient_data_error():
    single_row_df = pd.DataFrame(
        {
            "trade_date": ["2024-01-01"],
            "close": [100.0],
        }
    )
    with pytest.raises(InsufficientDataError):
        calculate_daily_simple_returns(single_row_df)

    with pytest.raises(InsufficientDataError):
        calculate_daily_log_returns(single_row_df)

    with pytest.raises(InsufficientDataError):
        calculate_annualized_volatility(single_row_df)
