"""Quantitative financial analytics package for NiftyLens.

Provides deterministic, side-effect-free, vectorized calculations for:
    - Daily simple & logarithmic returns, cumulative returns, rolling returns
    - Annualized volatility, drawdown series, Maximum Drawdown (MDD)
    - Trend indicators: Simple Moving Average (SMA), Exponential Moving Average (EMA)
    - Momentum indicators: Relative Strength Index (RSI), MACD
    - Volatility indicators: Average True Range (ATR), Bollinger Bands
    - Benchmark-relative metrics: Paired return alignment, Beta, Correlation, Information Ratio
"""

from niftylens.analytics.benchmark import (
    BenchmarkComparisonResult,
    align_asset_and_benchmark,
    calculate_benchmark_metrics,
    calculate_beta,
    calculate_correlation,
)
from niftylens.analytics.contracts import (
    AnalyticsError,
    InsufficientDataError,
    validate_analytics_input,
)
from niftylens.analytics.momentum import (
    calculate_macd,
    calculate_rsi,
)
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
from niftylens.analytics.trend import (
    calculate_ema,
    calculate_sma,
    calculate_trend_indicators,
)
from niftylens.analytics.volatility import (
    calculate_atr,
    calculate_bollinger_bands,
)

__all__ = [
    "AnalyticsError",
    "BenchmarkComparisonResult",
    "InsufficientDataError",
    "align_asset_and_benchmark",
    "calculate_annualized_volatility",
    "calculate_atr",
    "calculate_benchmark_metrics",
    "calculate_beta",
    "calculate_bollinger_bands",
    "calculate_correlation",
    "calculate_cumulative_returns",
    "calculate_daily_log_returns",
    "calculate_daily_simple_returns",
    "calculate_drawdown_series",
    "calculate_ema",
    "calculate_macd",
    "calculate_max_drawdown",
    "calculate_rolling_period_returns",
    "calculate_rsi",
    "calculate_sma",
    "calculate_total_period_return",
    "calculate_trend_indicators",
    "validate_analytics_input",
]
