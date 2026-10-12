"""Benchmark-relative analytics: aligned returns, cumulative comparison, beta, and correlation."""

from dataclasses import dataclass

import numpy as np
import pandas as pd

from niftylens.analytics.contracts import InsufficientDataError, validate_analytics_input
from niftylens.analytics.returns import calculate_daily_simple_returns


@dataclass(frozen=True)
class BenchmarkComparisonResult:
    """Structured summary of benchmark-relative quantitative performance metrics."""

    symbol: str
    benchmark_symbol: str
    overlapping_sessions: int
    beta: float
    correlation: float
    asset_annualized_return: float
    benchmark_annualized_return: float
    asset_annualized_volatility: float
    benchmark_annualized_volatility: float
    tracking_error_annualized: float
    information_ratio: float
    cumulative_relative_performance: float


def align_asset_and_benchmark(
    asset_df: pd.DataFrame,
    benchmark_df: pd.DataFrame,
    asset_price_col: str = "close",
    bench_price_col: str = "close",
) -> pd.DataFrame:
    """Align asset and benchmark series on common trading dates and calculate paired returns.

    Semantics:
        - Strict inner join on `trade_date`; sessions where either instrument did not trade are excluded.
        - Neither caller DataFrame is mutated.
        - Chronologically sorted by trade_date.

    Args:
        asset_df: Historical DataFrame for target instrument.
        benchmark_df: Historical DataFrame for benchmark index/asset.
        asset_price_col: Price column for asset (default: 'close').
        bench_price_col: Price column for benchmark (default: 'close').

    Returns:
        DataFrame with columns:
            ['trade_date', 'asset_price', 'bench_price', 'asset_return', 'bench_return'].
    """
    clean_asset = validate_analytics_input(
        asset_df, price_column=asset_price_col, min_observations=2
    )
    clean_bench = validate_analytics_input(
        benchmark_df, price_column=bench_price_col, min_observations=2
    )

    clean_asset["asset_return"] = calculate_daily_simple_returns(
        clean_asset, price_column=asset_price_col
    )
    clean_bench["bench_return"] = calculate_daily_simple_returns(
        clean_bench, price_column=bench_price_col
    )

    merged = pd.merge(
        clean_asset[["trade_date", asset_price_col, "asset_return"]].rename(
            columns={asset_price_col: "asset_price"}
        ),
        clean_bench[["trade_date", bench_price_col, "bench_return"]].rename(
            columns={bench_price_col: "bench_price"}
        ),
        on="trade_date",
        how="inner",
    ).dropna()

    return merged.sort_values("trade_date").reset_index(drop=True)


def calculate_beta(
    aligned_df: pd.DataFrame,
    min_periods: int = 20,
) -> float:
    """Calculate sample Beta (market risk sensitivity) relative to the benchmark.

    Formula:
        Beta = Cov(R_asset, R_bench) / Var(R_bench)

    Edge Cases:
        - If overlapping sessions < min_periods, raises InsufficientDataError.
        - If Var(R_bench) == 0 (benchmark is completely flat), raises InsufficientDataError.

    Args:
        aligned_df: Output from align_asset_and_benchmark.
        min_periods: Minimum overlapping observation count required (default: 20).

    Returns:
        Beta coefficient as float.
    """
    if len(aligned_df) < min_periods:
        raise InsufficientDataError(
            f"Beta calculation requires at least {min_periods} overlapping sessions, "
            f"got {len(aligned_df)}."
        )

    r_asset = aligned_df["asset_return"].to_numpy(dtype=float)
    r_bench = aligned_df["bench_return"].to_numpy(dtype=float)

    cov_matrix = np.cov(r_asset, r_bench, ddof=1)
    cov_ab = float(cov_matrix[0, 1])
    var_b = float(cov_matrix[1, 1])

    if var_b <= 1e-12:
        raise InsufficientDataError(
            "Benchmark return variance is zero or negligible; Beta is undefined."
        )

    return float(cov_ab / var_b)


def calculate_correlation(
    aligned_df: pd.DataFrame,
    min_periods: int = 20,
) -> float:
    """Calculate Pearson correlation coefficient between asset and benchmark returns.

    Formula:
        Correlation = Cov(R_asset, R_bench) / (sigma_asset * sigma_bench)

    Args:
        aligned_df: Output from align_asset_and_benchmark.
        min_periods: Minimum overlapping observations (default: 20).

    Returns:
        Correlation coefficient as float in range [-1.0, 1.0].
    """
    if len(aligned_df) < min_periods:
        raise InsufficientDataError(
            f"Correlation calculation requires at least {min_periods} overlapping sessions, "
            f"got {len(aligned_df)}."
        )

    r_asset = aligned_df["asset_return"].to_numpy(dtype=float)
    r_bench = aligned_df["bench_return"].to_numpy(dtype=float)

    cov_matrix = np.cov(r_asset, r_bench, ddof=1)
    cov_ab = float(cov_matrix[0, 1])
    std_a = np.sqrt(float(cov_matrix[0, 0]))
    std_b = np.sqrt(float(cov_matrix[1, 1]))

    if std_a <= 1e-12 or std_b <= 1e-12:
        raise InsufficientDataError(
            "Return standard deviation of asset or benchmark is zero; correlation is undefined."
        )

    corr = cov_ab / (std_a * std_b)
    # Clip to mathematical bounds to prevent floating point drift outside [-1.0, 1.0]
    return float(np.clip(corr, -1.0, 1.0))


def calculate_benchmark_metrics(
    asset_df: pd.DataFrame,
    benchmark_df: pd.DataFrame,
    asset_symbol: str = "ASSET",
    benchmark_symbol: str = "BENCHMARK",
    min_periods: int = 20,
    annualization_factor: float = 252.0,
    asset_price_col: str = "close",
    bench_price_col: str = "close",
) -> BenchmarkComparisonResult:
    """Compute comprehensive benchmark-relative quantitative risk and return metrics.

    Args:
        asset_df: Historical DataFrame for target instrument.
        benchmark_df: Historical DataFrame for benchmark.
        asset_symbol: Identifier for the asset.
        benchmark_symbol: Identifier for the benchmark (e.g. 'NIFTY50').
        min_periods: Minimum required overlapping sessions (default: 20).
        annualization_factor: Trading sessions per year (default: 252.0).
        asset_price_col: Asset price column.
        bench_price_col: Benchmark price column.

    Returns:
        BenchmarkComparisonResult dataclass.
    """
    aligned = align_asset_and_benchmark(
        asset_df,
        benchmark_df,
        asset_price_col=asset_price_col,
        bench_price_col=bench_price_col,
    )

    if len(aligned) < min_periods:
        raise InsufficientDataError(
            f"Benchmark comparison requires at least {min_periods} overlapping sessions, "
            f"got {len(aligned)}."
        )

    r_asset = aligned["asset_return"].to_numpy(dtype=float)
    r_bench = aligned["bench_return"].to_numpy(dtype=float)
    n = len(aligned)

    # Beta and Correlation
    beta = calculate_beta(aligned, min_periods=min_periods)
    correlation = calculate_correlation(aligned, min_periods=min_periods)

    # Annualized Returns
    p_asset_start = aligned["asset_price"].iloc[0]
    p_asset_end = aligned["asset_price"].iloc[-1]
    asset_tot_ret = (p_asset_end - p_asset_start) / p_asset_start
    asset_ann_ret = (1.0 + asset_tot_ret) ** (annualization_factor / n) - 1.0

    p_bench_start = aligned["bench_price"].iloc[0]
    p_bench_end = aligned["bench_price"].iloc[-1]
    bench_tot_ret = (p_bench_end - p_bench_start) / p_bench_start
    bench_ann_ret = (1.0 + bench_tot_ret) ** (annualization_factor / n) - 1.0

    # Annualized Volatilities
    asset_ann_vol = float(np.std(r_asset, ddof=1) * np.sqrt(annualization_factor))
    bench_ann_vol = float(np.std(r_bench, ddof=1) * np.sqrt(annualization_factor))

    # Tracking Error & Information Ratio
    excess_daily = r_asset - r_bench
    tracking_error = float(np.std(excess_daily, ddof=1) * np.sqrt(annualization_factor))

    info_ratio = (
        float((asset_ann_ret - bench_ann_ret) / tracking_error) if tracking_error > 1e-12 else 0.0
    )

    # Cumulative relative performance ratio
    rel_perf = float(((1.0 + asset_tot_ret) / (1.0 + bench_tot_ret)) - 1.0)

    return BenchmarkComparisonResult(
        symbol=asset_symbol,
        benchmark_symbol=benchmark_symbol,
        overlapping_sessions=n,
        beta=float(round(beta, 4)),
        correlation=float(round(correlation, 4)),
        asset_annualized_return=float(round(asset_ann_ret, 4)),
        benchmark_annualized_return=float(round(bench_ann_ret, 4)),
        asset_annualized_volatility=float(round(asset_ann_vol, 4)),
        benchmark_annualized_volatility=float(round(bench_ann_vol, 4)),
        tracking_error_annualized=float(round(tracking_error, 4)),
        information_ratio=float(round(info_ratio, 4)),
        cumulative_relative_performance=float(round(rel_perf, 4)),
    )
