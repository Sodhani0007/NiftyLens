"""Backtest result reporting, equity curve serialization, and provenance metadata."""

import json
from dataclasses import dataclass, field
from typing import Any

import pandas as pd

from niftylens.backtesting.config import BacktestConfig
from niftylens.backtesting.metrics import BacktestMetrics, calculate_portfolio_metrics
from niftylens.backtesting.portfolio import Portfolio


@dataclass
class BacktestResult:
    """Comprehensive backtest run artifact packaging metrics, portfolio history, and provenance.

    Attributes:
        strategy_name: Identifier of the tested quantitative strategy.
        config: Backtest configuration used for the run.
        metrics: Evaluated performance, risk, and benchmark metrics.
        portfolio: Complete final portfolio state.
        provenance: Run reproducibility and environmental metadata.
    """

    strategy_name: str
    config: BacktestConfig
    metrics: BacktestMetrics
    portfolio: Portfolio
    provenance: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_run(
        self,
        strategy_name: str,
        config: BacktestConfig,
        portfolio: Portfolio,
        benchmark_series: pd.Series | None = None,
        universe_symbols: list[str] | None = None,
    ) -> "BacktestResult":
        """Factory assembling BacktestResult from completed portfolio simulation."""
        metrics = calculate_portfolio_metrics(
            snapshots=portfolio.daily_snapshots,
            fills=portfolio.fills,
            benchmark_prices=benchmark_series,
            risk_free_rate=config.risk_free_rate,
            annualization_factor=config.annualization_factor,
            total_dividends_received=portfolio.total_dividends_received,
        )

        provenance = {
            "strategy_name": strategy_name,
            "is_synthetic": config.is_synthetic,
            "data_source_disclaimer": (
                "SYNTHETIC FIXTURE RUN — NOT REAL HISTORICAL MARKET PERFORMANCE"
                if config.is_synthetic
                else "HISTORICAL MARKET DATA"
            ),
            "survivorship_bias_warning": (
                "Historical index constituents table unavailable; survivorship-bias-free "
                "historical backtesting cannot be claimed."
            ),
            "start_date": str(config.start_date) if config.start_date else None,
            "end_date": str(config.end_date) if config.end_date else None,
            "execution_convention": config.execution_convention.value,
            "rebalance_frequency": config.rebalance_frequency.value,
            "initial_capital": config.initial_capital,
            "cash_reserve_pct": config.cash_reserve_pct,
            "max_position_pct": config.max_position_pct,
            "max_positions": config.max_positions,
            "benchmark_symbol": config.benchmark_symbol,
            "universe_symbols_count": len(universe_symbols) if universe_symbols else None,
            "universe_symbols": universe_symbols,
        }

        return BacktestResult(
            strategy_name=strategy_name,
            config=config,
            metrics=metrics,
            portfolio=portfolio,
            provenance=provenance,
        )

    @property
    def equity_curve(self) -> pd.DataFrame:
        """Tabular daily portfolio valuation time series."""
        records = []
        for s in self.portfolio.daily_snapshots:
            records.append(
                {
                    "trade_date": s.as_of_date,
                    "cash": s.cash,
                    "equity_value": s.equity_value,
                    "total_value": s.total_value,
                    "holdings_count": s.holdings_count,
                    "daily_return": s.daily_return,
                    "daily_pnl": s.daily_pnl,
                }
            )
        df = pd.DataFrame(records)
        if not df.empty:
            df["trade_date"] = pd.to_datetime(df["trade_date"])
            df.set_index("trade_date", inplace=True)
            df["peak"] = df["total_value"].cummax()
            df["drawdown"] = (df["total_value"] - df["peak"]) / df["peak"]
        return df

    @property
    def trade_log(self) -> pd.DataFrame:
        """Tabular record of all executed trade fills."""
        records = []
        for f in self.portfolio.fills:
            records.append(
                {
                    "fill_id": f.fill_id,
                    "order_id": f.order_id,
                    "execution_date": f.execution_date,
                    "symbol": f.symbol,
                    "side": f.side.value,
                    "quantity": f.quantity,
                    "raw_price": f.raw_price,
                    "executed_price": f.executed_price,
                    "commission_and_fees": f.commission_and_fees,
                    "gross_turnover": f.gross_turnover,
                    "net_cash_flow": f.net_cash_flow,
                }
            )
        df = pd.DataFrame(records)
        if not df.empty:
            df["execution_date"] = pd.to_datetime(df["execution_date"])
        return df

    @property
    def trades_table(self) -> pd.DataFrame:
        """Tabular record of executed trade fills (alias for trade_log)."""
        return self.trade_log

    def to_dict(self) -> dict[str, Any]:
        """Convert complete backtest result to structured dictionary for serialization."""
        return {
            "provenance": self.provenance,
            "metrics": self.metrics.to_dict(),
            "final_portfolio": {
                "initial_capital": self.portfolio.initial_capital,
                "final_cash": round(self.portfolio.cash, 2),
                "total_fees_paid": round(self.portfolio.total_fees_paid, 2),
                "total_dividends_received": round(self.portfolio.total_dividends_received, 2),
                "open_positions": {
                    s: pos.quantity
                    for s, pos in self.portfolio.positions.items()
                    if pos.quantity > 0
                },
            },
            "summary": {
                "total_trades": len(self.portfolio.fills),
                "total_snapshots": len(self.portfolio.daily_snapshots),
                "total_corporate_actions": len(self.portfolio.corporate_action_log),
            },
        }

    def to_json(self, indent: int = 2) -> str:
        """Export result summary as structured JSON."""
        return json.dumps(self.to_dict(), indent=indent, default=str)
