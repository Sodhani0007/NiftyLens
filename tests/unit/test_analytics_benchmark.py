"""Unit tests for benchmark-relative analytics: alignment, beta, correlation, and performance metrics."""

import math

import numpy as np
import pandas as pd
import pytest

from niftylens.analytics.benchmark import (
    align_asset_and_benchmark,
    calculate_benchmark_metrics,
    calculate_beta,
    calculate_correlation,
)
from niftylens.analytics.contracts import InsufficientDataError


@pytest.fixture
def paired_data():
    """Synthetic paired dataset where asset moves with 1.5x sensitivity to benchmark.

    Bench prices: 100, 102, 100.98, 105.0192 (returns: +2%, -1%, +4%)
    Asset prices: 100, 103, 101.455, 107.5423 (returns: +3%, -1.5%, +6%)
    So R_asset = 1.5 * R_bench exactly!
    """
    bench_df = pd.DataFrame(
        {
            "trade_date": ["2024-01-01", "2024-01-02", "2024-01-03", "2024-01-04"],
            "close": [100.0, 102.0, 100.98, 105.0192],
        }
    )
    asset_df = pd.DataFrame(
        {
            "trade_date": ["2024-01-01", "2024-01-02", "2024-01-03", "2024-01-04"],
            "close": [100.0, 103.0, 101.455, 107.5423],
        }
    )
    return asset_df, bench_df


def test_align_asset_and_benchmark(paired_data):
    asset_df, bench_df = paired_data
    # Add an unaligned date to asset_df
    asset_df_extra = pd.concat(
        [
            asset_df,
            pd.DataFrame({"trade_date": ["2024-01-05"], "close": [110.0]}),
        ],
        ignore_index=True,
    )

    aligned = align_asset_and_benchmark(asset_df_extra, bench_df)
    # The first date has NaN return, so dropna leaves the 3 paired return rows
    assert len(aligned) == 3
    assert list(aligned.columns) == [
        "trade_date",
        "asset_price",
        "asset_return",
        "bench_price",
        "bench_return",
    ]
    assert "2024-01-05" not in [str(d) for d in aligned["trade_date"]]


def test_calculate_beta_and_correlation_exact(paired_data):
    asset_df, bench_df = paired_data
    aligned = align_asset_and_benchmark(asset_df, bench_df)

    # With min_periods=3
    beta = calculate_beta(aligned, min_periods=3)
    corr = calculate_correlation(aligned, min_periods=3)

    # R_asset is exactly 1.5 * R_bench, so Beta = 1.5, Corr = 1.0
    assert math.isclose(beta, 1.5, abs_tol=1e-5)
    assert math.isclose(corr, 1.0, abs_tol=1e-5)


def test_insufficient_periods_for_beta_and_corr(paired_data):
    asset_df, bench_df = paired_data
    aligned = align_asset_and_benchmark(asset_df, bench_df)

    # Defaults require 20 periods, we only have 3
    with pytest.raises(InsufficientDataError, match="requires at least 20 overlapping sessions"):
        calculate_beta(aligned)

    with pytest.raises(InsufficientDataError, match="requires at least 20 overlapping sessions"):
        calculate_correlation(aligned)


def test_zero_variance_benchmark():
    # Benchmark returns are all 0
    bench_df = pd.DataFrame(
        {
            "trade_date": [f"2024-01-0{i}" for i in range(1, 6)],
            "close": [100.0, 100.0, 100.0, 100.0, 100.0],
        }
    )
    asset_df = pd.DataFrame(
        {
            "trade_date": [f"2024-01-0{i}" for i in range(1, 6)],
            "close": [100.0, 102.0, 104.0, 106.0, 108.0],
        }
    )
    aligned = align_asset_and_benchmark(asset_df, bench_df)

    with pytest.raises(InsufficientDataError, match="variance is zero or negligible"):
        calculate_beta(aligned, min_periods=2)

    with pytest.raises(InsufficientDataError, match="standard deviation.*is zero"):
        calculate_correlation(aligned, min_periods=2)


def test_calculate_benchmark_metrics():
    # Generate 30 sessions of synthetic data
    dates = [f"2024-01-{i:02d}" for i in range(1, 31)]
    # Random walk with set seed
    np.random.seed(42)
    bench_returns = np.random.normal(0.0005, 0.01, 30)
    asset_returns = 1.2 * bench_returns + np.random.normal(0.0, 0.005, 30)

    bench_prices = [100.0]
    asset_prices = [100.0]
    for br, ar in zip(bench_returns, asset_returns, strict=True):
        bench_prices.append(bench_prices[-1] * (1.0 + br))
        asset_prices.append(asset_prices[-1] * (1.0 + ar))

    bench_df = pd.DataFrame({"trade_date": dates, "close": bench_prices[:30]})
    asset_df = pd.DataFrame({"trade_date": dates, "close": asset_prices[:30]})

    result = calculate_benchmark_metrics(
        asset_df,
        bench_df,
        asset_symbol="RELIANCE",
        benchmark_symbol="NIFTY50",
        min_periods=20,
    )

    assert result.symbol == "RELIANCE"
    assert result.benchmark_symbol == "NIFTY50"
    assert result.overlapping_sessions == 29
    assert result.beta > 0.0
    assert -1.0 <= result.correlation <= 1.0
    assert result.tracking_error_annualized >= 0.0
