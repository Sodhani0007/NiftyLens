"""Configuration dataclasses and execution conventions for event-driven backtesting."""

from dataclasses import dataclass
from datetime import date
from enum import StrEnum


class ExecutionConvention(StrEnum):
    """Timing convention governing when orders are simulated and executed.

    Conventions:
        - NEXT_OPEN: Signal generated at Day T close, order executed at Day T+1 Open.
          This is the conservative standard preventing closing-price lookahead bias.
        - SAME_CLOSE: Signal generated at Day T close, order executed at Day T Close.
          Assumes market-on-close (MOC) order placement before session end.
    """

    NEXT_OPEN = "NEXT_OPEN"
    SAME_CLOSE = "SAME_CLOSE"


class RebalanceFrequency(StrEnum):
    """Frequency schedule for strategy portfolio rebalancing."""

    DAILY = "DAILY"
    WEEKLY = "WEEKLY"
    MONTHLY = "MONTHLY"
    PERIODIC_SESSIONS = "PERIODIC_SESSIONS"


@dataclass
class BacktestConfig:
    """Comprehensive configuration governing the historical backtesting simulation.

    Attributes:
        start_date: Start date of the backtest simulation window.
        end_date: End date of the backtest simulation window.
        initial_capital: Initial cash endowment (default: 1,000,000 INR).
        cash_reserve_pct: Minimum unallocated cash reserve buffer (default: 0.01 -> 1%).
        max_position_pct: Maximum allowed portfolio weight per asset (default: 0.25 -> 25%).
        max_positions: Maximum simultaneous portfolio holdings (default: 10).
        execution_convention: Execution timing convention (default: NEXT_OPEN).
        rebalance_frequency: Rebalance schedule (default: MONTHLY).
        rebalance_interval_sessions: Trading sessions between rebalances if PERIODIC_SESSIONS.
        risk_free_rate: Annualized risk-free rate for Sharpe ratio calculation (default: 0.06 -> 6%).
        annualization_factor: Active trading sessions per calendar year (default: 252.0).
        benchmark_symbol: Benchmark ticker symbol for relative performance (default: None).
        price_basis: Historical price column used for screening signals (default: 'adj_close').
        is_synthetic: Flag indicating whether backtest runs on synthetic data (default: True).
    """

    start_date: date | None = None
    end_date: date | None = None
    initial_capital: float = 1_000_000.0
    cash_reserve_pct: float = 0.01
    max_position_pct: float = 0.25
    max_positions: int = 10
    execution_convention: ExecutionConvention = ExecutionConvention.NEXT_OPEN
    rebalance_frequency: RebalanceFrequency = RebalanceFrequency.MONTHLY
    rebalance_interval_sessions: int = 20
    risk_free_rate: float = 0.06
    annualization_factor: float = 252.0
    benchmark_symbol: str | None = None
    price_basis: str = "adj_close"
    is_synthetic: bool = True

    def __post_init__(self) -> None:
        if self.initial_capital <= 0:
            raise ValueError(
                f"initial_capital must be strictly positive. Got {self.initial_capital}"
            )
        if not 0.0 <= self.cash_reserve_pct < 1.0:
            raise ValueError(
                f"cash_reserve_pct must be in range [0.0, 1.0). Got {self.cash_reserve_pct}"
            )
        if not 0.0 < self.max_position_pct <= 1.0:
            raise ValueError(
                f"max_position_pct must be in range (0.0, 1.0]. Got {self.max_position_pct}"
            )
        if self.max_positions < 1:
            raise ValueError(f"max_positions must be >= 1. Got {self.max_positions}")
        if self.rebalance_interval_sessions < 1:
            raise ValueError(
                f"rebalance_interval_sessions must be >= 1. Got {self.rebalance_interval_sessions}"
            )
        if self.start_date and self.end_date and self.start_date > self.end_date:
            raise ValueError(
                f"start_date ({self.start_date}) cannot be after end_date ({self.end_date})"
            )
