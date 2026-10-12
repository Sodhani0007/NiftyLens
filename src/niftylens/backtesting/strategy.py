"""Strategy interfaces and concrete implementations for quantitative backtesting."""

from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import date

import pandas as pd

from niftylens.backtesting.config import RebalanceFrequency
from niftylens.backtesting.portfolio import Portfolio
from niftylens.screening.engine import StockScreener
from niftylens.screening.models import CandidateData


@dataclass
class StrategyContext:
    """Point-in-time runtime context provided to the strategy at each decision session.

    Attributes:
        as_of_date: Date of the decision cutoff (close of session T).
        portfolio: Current portfolio state.
        session_index: Zero-indexed count of trading sessions evaluated so far.
        market_data: Historical daily price DataFrames up to as_of_date keyed by symbol.
        universe_symbols: List of active instruments available in the universe on as_of_date.
    """

    as_of_date: date
    portfolio: Portfolio
    session_index: int
    market_data: dict[str, pd.DataFrame]
    universe_symbols: list[str]


class BaseStrategy(ABC):
    """Abstract base class defining the strategy signal generation interface."""

    def __init__(self, name: str = "BaseStrategy") -> None:
        self.name = name

    @abstractmethod
    def generate_target_weights(self, context: StrategyContext) -> dict[str, float]:
        """Generate point-in-time target portfolio weights.

        Args:
            context: StrategyContext containing market data strictly up to as_of_date.

        Returns:
            Dict mapping equity symbol to target weight (in range [0.0, 1.0]).
        """
        ...

    def is_rebalance_due(
        self,
        context: StrategyContext,
        frequency: RebalanceFrequency,
        interval_sessions: int = 20,
    ) -> bool:
        """Determine whether the strategy should rebalance on the current session."""
        if context.session_index == 0:
            return True

        if frequency == RebalanceFrequency.DAILY:
            return True
        elif frequency == RebalanceFrequency.PERIODIC_SESSIONS:
            return context.session_index % interval_sessions == 0
        elif frequency == RebalanceFrequency.WEEKLY:
            # Rebalance on Mondays or first session of the week
            return context.as_of_date.weekday() == 0
        elif frequency == RebalanceFrequency.MONTHLY:
            # Rebalance on the first trading session of a new calendar month
            # Checked by comparing with previous snapshot date if available
            if context.portfolio.daily_snapshots:
                prev_date = context.portfolio.daily_snapshots[-1].as_of_date
                return prev_date.month != context.as_of_date.month
            return False

        return False


class BuyAndHoldStrategy(BaseStrategy):
    """Buy-and-hold strategy holding a fixed basket of symbols from initial session."""

    def __init__(self, symbols: list[str], name: str = "BuyAndHold") -> None:
        super().__init__(name=name)
        if not symbols:
            raise ValueError("BuyAndHoldStrategy requires at least one symbol")
        self.symbols = sorted(symbols)

    def generate_target_weights(self, context: StrategyContext) -> dict[str, float]:
        """Allocate equal weight across target symbols on inception, retain holdings thereafter."""
        if context.session_index == 0:
            n = len(self.symbols)
            return dict.fromkeys(self.symbols, 1.0 / n)

    def is_rebalance_due(
        self,
        context: StrategyContext,
        frequency: RebalanceFrequency,
        interval_sessions: int = 20,
    ) -> bool:
        """Buy and hold trades strictly on the inception session (session_index == 0)."""
        return context.session_index == 0


class EqualWeightPeriodicRebalanceStrategy(BaseStrategy):
    """Periodic rebalancing strategy resetting predefined basket to equal weights."""

    def __init__(
        self,
        symbols: list[str],
        name: str = "EqualWeightPeriodic",
    ) -> None:
        super().__init__(name=name)
        if not symbols:
            raise ValueError("EqualWeightPeriodicRebalanceStrategy requires at least one symbol")
        self.symbols = sorted(symbols)

    def generate_target_weights(self, context: StrategyContext) -> dict[str, float]:
        """Generate equal target weights for all configured symbols."""
        n = len(self.symbols)
        return dict.fromkeys(self.symbols, 1.0 / n)


class ScreeningStrategy(BaseStrategy):
    """Quantitative strategy driven by Phase 5 StockScreener point-in-time ranking."""

    def __init__(
        self,
        screener: StockScreener,
        max_holdings: int = 10,
        max_position_pct: float = 0.25,
        name: str = "ScreeningMomentumStrategy",
    ) -> None:
        super().__init__(name=name)
        self.screener = screener
        self.max_holdings = max_holdings
        self.max_position_pct = max_position_pct

    def generate_target_weights(self, context: StrategyContext) -> dict[str, float]:
        """Screen and rank available candidates using point-in-time historical data.

        Guarantees:
            - Only data available on or before context.as_of_date is provided to the screener.
            - Candidates excluded by filters are omitted.
            - Top eligible candidates are allocated weights up to max_position_pct.
        """
        # Build candidate data list filtered strictly to as_of_date
        candidates = []
        for sym in context.universe_symbols:
            df = context.market_data.get(sym)
            if df is None or df.empty:
                continue

            # Ensure point-in-time slice
            if "trade_date" in df.columns:
                pit_df = df[df["trade_date"] <= context.as_of_date].copy()
            else:
                pit_df = df.copy()

            if not pit_df.empty:
                candidates.append(CandidateData(symbol=sym, bars=pit_df))

        if not candidates:
            return {}

        # Screen candidates point-in-time
        report = self.screener.screen(universe=candidates, as_of_date=context.as_of_date)
        eligible = report.eligible_candidates

        if not eligible:
            return {}

        # Select top candidates up to max_holdings
        selected = eligible[: self.max_holdings]
        k = len(selected)

        # Equal weight allocation among selected candidates, bounded by max_position_pct
        target_weight = min(1.0 / k, self.max_position_pct)
        return {c.symbol: target_weight for c in selected}
