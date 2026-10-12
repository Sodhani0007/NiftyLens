"""Returns, performance measurement, and drawdown risk metrics."""

import numpy as np
import pandas as pd

from niftylens.analytics.contracts import InsufficientDataError, validate_analytics_input


def calculate_daily_simple_returns(
    df: pd.DataFrame,
    price_column: str = "close",
) -> pd.Series:
    """Calculate daily simple discrete percentage returns.

    Formula:
        R_t = (P_t - P_{t-1}) / P_{t-1} = P_t / P_{t-1} - 1

    Semantics:
        - The first observation R_0 is NaN (no prior session).
        - Trailing only; no future lookahead.

    Args:
        df: Input DataFrame containing historical price series.
        price_column: Target price basis column ('close', 'adj_close', etc.).

    Returns:
        pd.Series containing daily simple returns, indexed aligned with df.
    """
    clean_df = validate_analytics_input(df, price_column=price_column, min_observations=2)
    prices = clean_df[price_column]
    returns = prices.pct_change(fill_method=None)
    returns.name = "daily_simple_return"
    return returns


def calculate_daily_log_returns(
    df: pd.DataFrame,
    price_column: str = "close",
) -> pd.Series:
    """Calculate continuously compounded logarithmic returns.

    Formula:
        r_t = ln(P_t / P_{t-1}) = ln(P_t) - ln(P_{t-1})

    Semantics:
        - The first observation r_0 is NaN.
        - Additive across time intervals: r_{0->T} = sum(r_t).

    Args:
        df: Input DataFrame containing historical price series.
        price_column: Target price basis column.

    Returns:
        pd.Series of log returns.
    """
    clean_df = validate_analytics_input(df, price_column=price_column, min_observations=2)
    prices = clean_df[price_column]
    log_returns = np.log(prices / prices.shift(1))
    log_returns.name = "daily_log_return"
    return log_returns


def calculate_cumulative_returns(
    df: pd.DataFrame,
    price_column: str = "close",
) -> pd.Series:
    """Calculate cumulative compound capital return series relative to inception.

    Formula:
        CumReturn_t = (P_t - P_0) / P_0 = P_t / P_0 - 1

    Semantics:
        - Inception session (t=0) has CumReturn_0 = 0.0.
        - Represents cumulative price growth without cash-flow reinvestment distortion.

    Args:
        df: Input DataFrame containing historical price series.
        price_column: Target price basis column.

    Returns:
        pd.Series of cumulative returns.
    """
    clean_df = validate_analytics_input(df, price_column=price_column, min_observations=1)
    prices = clean_df[price_column]
    p0 = prices.iloc[0]
    cum_returns = (prices / p0) - 1.0
    cum_returns.name = "cumulative_return"
    return cum_returns


def calculate_rolling_period_returns(
    df: pd.DataFrame,
    window: int,
    price_column: str = "close",
) -> pd.Series:
    """Calculate trailing rolling period returns over a fixed number of trading sessions.

    Formula:
        RollingReturn_t(w) = (P_t - P_{t-w}) / P_{t-w}

    Semantics:
        - Observations for t < w are NaN (warm-up window).
        - Trailing window only; strictly prevents future lookahead bias.

    Args:
        df: Input DataFrame.
        window: Lookback period in trading sessions (w >= 1).
        price_column: Target price column.

    Returns:
        pd.Series of rolling window returns.
    """
    if window < 1:
        raise ValueError(f"Rolling return window must be positive (>= 1). Got {window}")

    clean_df = validate_analytics_input(df, price_column=price_column, min_observations=window + 1)
    prices = clean_df[price_column]
    rolling_ret = (prices / prices.shift(window)) - 1.0
    rolling_ret.name = f"rolling_{window}d_return"
    return rolling_ret


def calculate_total_period_return(
    df: pd.DataFrame,
    price_column: str = "close",
) -> float:
    """Calculate the single scalar total period return over the entire series.

    Formula:
        TotalReturn = (P_{end} - P_{start}) / P_{start}

    Args:
        df: Input DataFrame.
        price_column: Target price column.

    Returns:
        Total percentage return as float.
    """
    clean_df = validate_analytics_input(df, price_column=price_column, min_observations=1)
    p_start = clean_df[price_column].iloc[0]
    p_end = clean_df[price_column].iloc[-1]
    return float((p_end - p_start) / p_start)


def calculate_annualized_volatility(
    df: pd.DataFrame,
    price_column: str = "close",
    annualization_factor: float = 252.0,
    ddof: int = 1,
) -> float:
    """Calculate sample annualized volatility of daily simple returns.

    Formula:
        sigma_ann = sigma_daily * sqrt(annualization_factor)
        where sigma_daily is the sample standard deviation with ddof=1.

    Assumptions:
        - Conventional Indian equity market assumption is 252 trading sessions per calendar year.
        - Trading sessions do not equal calendar days (weekends/holidays excluded).

    Args:
        df: Input DataFrame.
        price_column: Target price column.
        annualization_factor: Number of trading sessions per year (default: 252.0).
        ddof: Degrees of freedom adjustment for sample standard deviation (default: 1).

    Returns:
        Annualized volatility as float.
    """
    daily_returns = calculate_daily_simple_returns(df, price_column=price_column).dropna()
    if len(daily_returns) < 2:
        raise InsufficientDataError("Annualized volatility requires at least 2 return observations")

    daily_vol = float(daily_returns.std(ddof=ddof))
    ann_vol = daily_vol * np.sqrt(annualization_factor)
    return float(ann_vol)


def calculate_drawdown_series(
    df: pd.DataFrame,
    price_column: str = "close",
) -> pd.DataFrame:
    """Calculate the peak wealth and percentage drawdown series over time.

    Formulas:
        Peak_t = max_{s <= t} P_s
        Drawdown_t = (P_t - Peak_t) / Peak_t <= 0.0

    Semantics:
        - At any new high water mark (peak), Drawdown_t = 0.0.
        - Negative values represent current decline from historical peak.

    Args:
        df: Input DataFrame.
        price_column: Target price column.

    Returns:
        DataFrame with ['trade_date', 'price', 'peak', 'drawdown'].
    """
    clean_df = validate_analytics_input(df, price_column=price_column, min_observations=1)
    prices = clean_df[price_column]
    peaks = prices.cummax()
    drawdown = (prices - peaks) / peaks

    return pd.DataFrame(
        {
            "trade_date": clean_df["trade_date"],
            "price": prices,
            "peak": peaks,
            "drawdown": drawdown,
        }
    )


def calculate_max_drawdown(
    df: pd.DataFrame,
    price_column: str = "close",
) -> float:
    """Calculate the single scalar Maximum Drawdown (MDD) of the price series.

    Formula:
        MDD = min_t Drawdown_t = min_t ((P_t - Peak_t) / Peak_t)

    Returns:
        Signed negative float representing the maximum peak-to-trough decline (e.g. -0.25 for -25%).
    """
    dd_df = calculate_drawdown_series(df, price_column=price_column)
    return float(dd_df["drawdown"].min())
