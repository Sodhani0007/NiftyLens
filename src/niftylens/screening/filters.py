"""Configurable screening filter rules using vectorized Phase 4 analytics."""

from abc import ABC, abstractmethod

import numpy as np
import pandas as pd

from niftylens.analytics.contracts import validate_analytics_input
from niftylens.analytics.momentum import calculate_rsi
from niftylens.analytics.returns import (
    calculate_annualized_volatility,
    calculate_rolling_period_returns,
)
from niftylens.analytics.trend import calculate_sma
from niftylens.screening.models import FilterResult


class BaseScreeningRule(ABC):
    """Abstract base class for deterministic, configurable screening rules."""

    @property
    @abstractmethod
    def name(self) -> str:
        """Unique identifying name for the rule."""
        pass

    @abstractmethod
    def evaluate(
        self,
        df: pd.DataFrame,
        symbol: str,
        price_column: str = "adj_close",
    ) -> FilterResult:
        """Evaluate the rule on the candidate's historical bar series.

        Args:
            df: Historical bars up to the evaluation cutoff date.
            symbol: Ticker symbol.
            price_column: Target price column.

        Returns:
            FilterResult object with passed status, actual value, threshold, and reason.
        """
        pass


class PriceAboveSmaRule(BaseScreeningRule):
    """Filters instruments where the latest price is strictly above its trailing SMA."""

    def __init__(self, window: int = 50) -> None:
        if window < 1:
            raise ValueError(f"SMA window must be >= 1. Got {window}")
        self.window = window

    @property
    def name(self) -> str:
        return f"PriceAboveSma_{self.window}"

    def evaluate(
        self,
        df: pd.DataFrame,
        symbol: str,
        price_column: str = "adj_close",
    ) -> FilterResult:
        if len(df) < self.window:
            return FilterResult(
                rule_name=self.name,
                passed=False,
                threshold_value=f"SMA({self.window})",
                reason=f"Insufficient history ({len(df)} bars) for SMA({self.window})",
            )

        try:
            clean_df = validate_analytics_input(
                df, price_column=price_column, min_observations=self.window
            )
            sma_series = calculate_sma(clean_df, window=self.window, price_column=price_column)
            latest_price = float(clean_df[price_column].iloc[-1])
            latest_sma = float(sma_series.iloc[-1])

            if np.isnan(latest_sma):
                return FilterResult(
                    rule_name=self.name,
                    passed=False,
                    threshold_value=self.window,
                    reason=f"SMA({self.window}) is NaN at evaluation date",
                )

            passed = latest_price > latest_sma
            reason = (
                f"Price ({latest_price:.2f}) > SMA({self.window}) ({latest_sma:.2f})"
                if passed
                else f"Price ({latest_price:.2f}) <= SMA({self.window}) ({latest_sma:.2f})"
            )
            return FilterResult(
                rule_name=self.name,
                passed=passed,
                actual_value=latest_price,
                threshold_value=latest_sma,
                reason=reason,
            )
        except Exception as exc:
            return FilterResult(
                rule_name=self.name,
                passed=False,
                reason=f"Evaluation error: {exc}",
            )


class SmaGoldenCrossRule(BaseScreeningRule):
    """Filters instruments where faster SMA is strictly above slower SMA (e.g. 50 > 200)."""

    def __init__(self, fast_window: int = 50, slow_window: int = 200) -> None:
        if fast_window >= slow_window:
            raise ValueError(
                f"fast_window ({fast_window}) must be strictly less than slow_window ({slow_window})"
            )
        self.fast_window = fast_window
        self.slow_window = slow_window

    @property
    def name(self) -> str:
        return f"SmaCross_{self.fast_window}_{self.slow_window}"

    def evaluate(
        self,
        df: pd.DataFrame,
        symbol: str,
        price_column: str = "adj_close",
    ) -> FilterResult:
        if len(df) < self.slow_window:
            return FilterResult(
                rule_name=self.name,
                passed=False,
                threshold_value=f"SMA({self.slow_window})",
                reason=(
                    f"Insufficient history ({len(df)} bars) for slower SMA({self.slow_window})"
                ),
            )

        try:
            clean_df = validate_analytics_input(
                df, price_column=price_column, min_observations=self.slow_window
            )
            fast_sma = calculate_sma(clean_df, window=self.fast_window, price_column=price_column)
            slow_sma = calculate_sma(clean_df, window=self.slow_window, price_column=price_column)

            val_fast = float(fast_sma.iloc[-1])
            val_slow = float(slow_sma.iloc[-1])

            if np.isnan(val_fast) or np.isnan(val_slow):
                return FilterResult(
                    rule_name=self.name,
                    passed=False,
                    reason="One or both SMA values are NaN",
                )

            passed = val_fast > val_slow
            reason = (
                f"SMA({self.fast_window}) ({val_fast:.2f}) > SMA({self.slow_window}) ({val_slow:.2f})"
                if passed
                else f"SMA({self.fast_window}) ({val_fast:.2f}) <= SMA({self.slow_window}) ({val_slow:.2f})"
            )
            return FilterResult(
                rule_name=self.name,
                passed=passed,
                actual_value=val_fast,
                threshold_value=val_slow,
                reason=reason,
            )
        except Exception as exc:
            return FilterResult(
                rule_name=self.name,
                passed=False,
                reason=f"Evaluation error: {exc}",
            )


class RsiRangeRule(BaseScreeningRule):
    """Filters instruments where RSI is within a configurable target band [min_rsi, max_rsi]."""

    def __init__(
        self,
        min_rsi: float = 30.0,
        max_rsi: float = 70.0,
        period: int = 14,
    ) -> None:
        if min_rsi > max_rsi:
            raise ValueError(f"min_rsi ({min_rsi}) cannot be greater than max_rsi ({max_rsi})")
        if period < 1:
            raise ValueError(f"RSI period must be >= 1. Got {period}")
        self.min_rsi = min_rsi
        self.max_rsi = max_rsi
        self.period = period

    @property
    def name(self) -> str:
        return f"RsiRange_{self.period}_{self.min_rsi}_{self.max_rsi}"

    def evaluate(
        self,
        df: pd.DataFrame,
        symbol: str,
        price_column: str = "adj_close",
    ) -> FilterResult:
        if len(df) < self.period + 1:
            return FilterResult(
                rule_name=self.name,
                passed=False,
                threshold_value=f"[{self.min_rsi}, {self.max_rsi}]",
                reason=f"Insufficient history ({len(df)} bars) for RSI({self.period})",
            )

        try:
            clean_df = validate_analytics_input(
                df, price_column=price_column, min_observations=self.period + 1
            )
            rsi_series = calculate_rsi(clean_df, period=self.period, price_column=price_column)
            latest_rsi = float(rsi_series.iloc[-1])

            if np.isnan(latest_rsi):
                return FilterResult(
                    rule_name=self.name,
                    passed=False,
                    reason=f"RSI({self.period}) is NaN at evaluation date",
                )

            passed = self.min_rsi <= latest_rsi <= self.max_rsi
            reason = (
                f"RSI({self.period}) ({latest_rsi:.2f}) within [{self.min_rsi}, {self.max_rsi}]"
                if passed
                else f"RSI({self.period}) ({latest_rsi:.2f}) outside [{self.min_rsi}, {self.max_rsi}]"
            )
            return FilterResult(
                rule_name=self.name,
                passed=passed,
                actual_value=latest_rsi,
                threshold_value=(self.min_rsi, self.max_rsi),
                reason=reason,
            )
        except Exception as exc:
            return FilterResult(
                rule_name=self.name,
                passed=False,
                reason=f"Evaluation error: {exc}",
            )


class PositiveReturnRule(BaseScreeningRule):
    """Filters instruments where trailing rolling period return is positive or exceeds threshold."""

    def __init__(self, window: int = 20, min_return: float = 0.0) -> None:
        if window < 1:
            raise ValueError(f"Rolling return window must be >= 1. Got {window}")
        self.window = window
        self.min_return = min_return

    @property
    def name(self) -> str:
        return f"PositiveReturn_{self.window}d"

    def evaluate(
        self,
        df: pd.DataFrame,
        symbol: str,
        price_column: str = "adj_close",
    ) -> FilterResult:
        if len(df) < self.window + 1:
            return FilterResult(
                rule_name=self.name,
                passed=False,
                threshold_value=self.min_return,
                reason=f"Insufficient observations ({len(df)} bars) for {self.window}-day return",
            )

        try:
            clean_df = validate_analytics_input(
                df, price_column=price_column, min_observations=self.window + 1
            )
            ret_series = calculate_rolling_period_returns(
                clean_df, window=self.window, price_column=price_column
            )
            latest_ret = float(ret_series.iloc[-1])

            if np.isnan(latest_ret):
                return FilterResult(
                    rule_name=self.name,
                    passed=False,
                    reason=f"{self.window}-day return is NaN",
                )

            passed = latest_ret >= self.min_return
            reason = (
                f"{self.window}-day return ({latest_ret * 100:.2f}%) >= {self.min_return * 100:.2f}%"
                if passed
                else f"{self.window}-day return ({latest_ret * 100:.2f}%) < {self.min_return * 100:.2f}%"
            )
            return FilterResult(
                rule_name=self.name,
                passed=passed,
                actual_value=latest_ret,
                threshold_value=self.min_return,
                reason=reason,
            )
        except Exception as exc:
            return FilterResult(
                rule_name=self.name,
                passed=False,
                reason=f"Evaluation error: {exc}",
            )


class MaxVolatilityRule(BaseScreeningRule):
    """Filters instruments whose historical annualized volatility does not exceed an upper limit."""

    def __init__(
        self,
        max_annualized_vol: float = 0.40,
        annualization_factor: float = 252.0,
    ) -> None:
        if max_annualized_vol <= 0:
            raise ValueError(f"max_annualized_vol must be positive. Got {max_annualized_vol}")
        self.max_annualized_vol = max_annualized_vol
        self.annualization_factor = annualization_factor

    @property
    def name(self) -> str:
        return f"MaxVolatility_{self.max_annualized_vol}"

    def evaluate(
        self,
        df: pd.DataFrame,
        symbol: str,
        price_column: str = "adj_close",
    ) -> FilterResult:
        if len(df) < 5:
            return FilterResult(
                rule_name=self.name,
                passed=False,
                threshold_value=self.max_annualized_vol,
                reason=f"Insufficient observations ({len(df)} bars) to estimate volatility",
            )

        try:
            clean_df = validate_analytics_input(df, price_column=price_column, min_observations=5)
            vol = calculate_annualized_volatility(
                clean_df,
                price_column=price_column,
                annualization_factor=self.annualization_factor,
            )

            passed = vol <= self.max_annualized_vol
            reason = (
                f"Annualized volatility ({vol * 100:.2f}%) <= {self.max_annualized_vol * 100:.2f}%"
                if passed
                else f"Annualized volatility ({vol * 100:.2f}%) > {self.max_annualized_vol * 100:.2f}%"
            )
            return FilterResult(
                rule_name=self.name,
                passed=passed,
                actual_value=vol,
                threshold_value=self.max_annualized_vol,
                reason=reason,
            )
        except Exception as exc:
            return FilterResult(
                rule_name=self.name,
                passed=False,
                reason=f"Evaluation error: {exc}",
            )


class MinTradedValueRule(BaseScreeningRule):
    """Filters instruments with average daily traded value (turnover proxy) above a threshold.

    Documentation of Liquidity Proxy:
        Traded value is computed daily as (Price * Volume) or from 'turnover' column if provided.
        The average is computed over a trailing lookback window (default: 20 sessions).
        If volume data is missing, non-positive, or non-finite, the rule fails with a clear reason.
    """

    def __init__(
        self,
        min_average_daily_value: float = 10_000_000.0,  # e.g. 1 Crore INR default
        window: int = 20,
    ) -> None:
        if min_average_daily_value <= 0:
            raise ValueError(
                f"min_average_daily_value must be positive. Got {min_average_daily_value}"
            )
        if window < 1:
            raise ValueError(f"Lookback window must be >= 1. Got {window}")
        self.min_average_daily_value = min_average_daily_value
        self.window = window

    @property
    def name(self) -> str:
        return f"MinTradedValue_{self.window}d_{self.min_average_daily_value}"

    def evaluate(
        self,
        df: pd.DataFrame,
        symbol: str,
        price_column: str = "adj_close",
    ) -> FilterResult:
        if len(df) < self.window:
            return FilterResult(
                rule_name=self.name,
                passed=False,
                threshold_value=self.min_average_daily_value,
                reason=f"Insufficient history ({len(df)} bars) for {self.window}-day average traded value",
            )

        if "volume" not in df.columns:
            return FilterResult(
                rule_name=self.name,
                passed=False,
                threshold_value=self.min_average_daily_value,
                reason="Volume column missing from input bars; cannot estimate traded value",
            )

        try:
            clean_df = validate_analytics_input(
                df, price_column=price_column, min_observations=self.window
            )
            trailing_slice = clean_df.tail(self.window)
            prices = trailing_slice[price_column].to_numpy(dtype=float)
            volumes = trailing_slice["volume"].to_numpy(dtype=float)

            if (volumes <= 0).any():
                return FilterResult(
                    rule_name=self.name,
                    passed=False,
                    reason="Non-positive volume observations detected in trailing window",
                )

            daily_turnover = prices * volumes
            avg_traded_value = float(np.mean(daily_turnover))

            passed = avg_traded_value >= self.min_average_daily_value
            reason = (
                f"Avg daily traded value ({avg_traded_value:,.2f}) >= {self.min_average_daily_value:,.2f}"
                if passed
                else f"Avg daily traded value ({avg_traded_value:,.2f}) < {self.min_average_daily_value:,.2f}"
            )
            return FilterResult(
                rule_name=self.name,
                passed=passed,
                actual_value=avg_traded_value,
                threshold_value=self.min_average_daily_value,
                reason=reason,
            )
        except Exception as exc:
            return FilterResult(
                rule_name=self.name,
                passed=False,
                reason=f"Evaluation error: {exc}",
            )


class MinObservationsRule(BaseScreeningRule):
    """Filters instruments that have at least a specified count of historical trading sessions."""

    def __init__(self, min_bars: int = 200) -> None:
        if min_bars < 1:
            raise ValueError(f"min_bars must be >= 1. Got {min_bars}")
        self.min_bars = min_bars

    @property
    def name(self) -> str:
        return f"MinObservations_{self.min_bars}"

    def evaluate(
        self,
        df: pd.DataFrame,
        symbol: str,
        price_column: str = "adj_close",
    ) -> FilterResult:
        n = len(df)
        passed = n >= self.min_bars
        reason = (
            f"Observation count ({n}) >= {self.min_bars}"
            if passed
            else f"Insufficient observations ({n} < {self.min_bars})"
        )
        return FilterResult(
            rule_name=self.name,
            passed=passed,
            actual_value=float(n),
            threshold_value=float(self.min_bars),
            reason=reason,
        )


class ExcludedSymbolsRule(BaseScreeningRule):
    """Explicitly excludes blacklisted or restricted symbols from screening results."""

    def __init__(self, excluded_symbols: set[str] | list[str]) -> None:
        self.excluded_symbols = {s.strip().upper() for s in excluded_symbols}

    @property
    def name(self) -> str:
        return "ExcludedSymbolsRule"

    def evaluate(
        self,
        df: pd.DataFrame,
        symbol: str,
        price_column: str = "adj_close",
    ) -> FilterResult:
        is_excluded = symbol.upper() in self.excluded_symbols
        passed = not is_excluded
        reason = (
            f"Symbol {symbol} is not excluded"
            if passed
            else f"Symbol {symbol} is in exclusion list: {sorted(self.excluded_symbols)}"
        )
        return FilterResult(
            rule_name=self.name,
            passed=passed,
            threshold_value="NOT_IN_EXCLUSION_SET",
            reason=reason,
        )
