"""Performance and risk analytics for portfolio backtesting evaluation."""

import math
from dataclasses import dataclass

import numpy as np
import pandas as pd

from niftylens.backtesting.orders import TradeFill
from niftylens.backtesting.portfolio import PortfolioSnapshot


@dataclass
class BacktestMetrics:
    """Comprehensive performance, risk, and benchmark-relative metrics.

    All annualization assumes a standard 252-session trading year.
    Undefined metrics (due to zero variance or insufficient sample) are set to None.
    """

    # Value & Return
    initial_portfolio_value: float
    final_portfolio_value: float
    total_return: float
    cagr: float | None
    annualized_volatility: float | None

    # Risk-adjusted
    sharpe_ratio: float | None
    sortino_ratio: float | None
    max_drawdown: float
    calmar_ratio: float | None

    # Benchmark-relative (None if no benchmark)
    benchmark_total_return: float | None
    benchmark_cagr: float | None
    active_return: float | None
    tracking_error: float | None
    information_ratio: float | None
    beta: float | None
    correlation: float | None

    # Trade & Execution Activity
    total_trades_count: int
    winning_trades_count: int
    losing_trades_count: int
    win_rate: float | None
    profit_factor: float | None
    average_trade_pnl: float | None
    total_fees_paid: float
    total_dividends_received: float
    portfolio_turnover: float

    # Session counts
    trading_sessions_count: int

    def to_dict(self) -> dict[str, float | int | None]:
        """Convert metrics to serializable dictionary."""
        return {
            "initial_portfolio_value": round(self.initial_portfolio_value, 2),
            "final_portfolio_value": round(self.final_portfolio_value, 2),
            "total_return": round(self.total_return, 4),
            "cagr": round(self.cagr, 4) if self.cagr is not None else None,
            "annualized_volatility": round(self.annualized_volatility, 4)
            if self.annualized_volatility is not None
            else None,
            "sharpe_ratio": round(self.sharpe_ratio, 4) if self.sharpe_ratio is not None else None,
            "sortino_ratio": round(self.sortino_ratio, 4)
            if self.sortino_ratio is not None
            else None,
            "max_drawdown": round(self.max_drawdown, 4),
            "calmar_ratio": round(self.calmar_ratio, 4) if self.calmar_ratio is not None else None,
            "benchmark_total_return": round(self.benchmark_total_return, 4)
            if self.benchmark_total_return is not None
            else None,
            "benchmark_cagr": round(self.benchmark_cagr, 4)
            if self.benchmark_cagr is not None
            else None,
            "active_return": round(self.active_return, 4)
            if self.active_return is not None
            else None,
            "tracking_error": round(self.tracking_error, 4)
            if self.tracking_error is not None
            else None,
            "information_ratio": round(self.information_ratio, 4)
            if self.information_ratio is not None
            else None,
            "beta": round(self.beta, 4) if self.beta is not None else None,
            "correlation": round(self.correlation, 4) if self.correlation is not None else None,
            "total_trades_count": self.total_trades_count,
            "winning_trades_count": self.winning_trades_count,
            "losing_trades_count": self.losing_trades_count,
            "win_rate": round(self.win_rate, 4) if self.win_rate is not None else None,
            "profit_factor": round(self.profit_factor, 4)
            if self.profit_factor is not None
            else None,
            "average_trade_pnl": round(self.average_trade_pnl, 2)
            if self.average_trade_pnl is not None
            else None,
            "total_fees_paid": round(self.total_fees_paid, 2),
            "total_dividends_received": round(self.total_dividends_received, 2),
            "portfolio_turnover": round(self.portfolio_turnover, 4),
            "trading_sessions_count": self.trading_sessions_count,
        }


def calculate_portfolio_metrics(
    snapshots: list[PortfolioSnapshot],
    fills: list[TradeFill],
    benchmark_prices: pd.Series | None = None,
    risk_free_rate: float = 0.06,
    annualization_factor: float = 252.0,
    min_sessions_for_annualization: int = 5,
    total_dividends_received: float = 0.0,
) -> BacktestMetrics:
    """Compute complete quantitative performance metrics from backtest execution records.

    Formulas & Methodologies:
        - Total Return: (V_end - V_start) / V_start
        - CAGR: (V_end / V_start) ** (annualization_factor / N) - 1 (kept as separate compounded growth metric)
        - Annualized Volatility: std(daily_returns) * sqrt(annualization_factor)
        - Daily Risk-Free Rate: (1 + risk_free_rate) ** (1 / annualization_factor) - 1
        - Periodic Excess Returns: r_e = daily_returns - daily_rf
        - Sharpe Ratio: (mean(r_e) / std(daily_returns)) * sqrt(annualization_factor)
        - Downside Deviation: sqrt(mean(min(0, r_e)**2))
        - Sortino Ratio: (mean(r_e) / Downside Deviation) * sqrt(annualization_factor)
        - Max Drawdown: max((Peak - Value) / Peak)
        - Periodic Active Returns: r_a = daily_returns - benchmark_returns
        - Tracking Error: std(r_a) * sqrt(annualization_factor)
        - Information Ratio: (mean(r_a) / std(r_a)) * sqrt(annualization_factor)
        - Beta: Cov(r_p, r_b) / Var(r_b)
        - Correlation: Corr(r_p, r_b)
    """
    if not snapshots:
        raise ValueError("Cannot calculate metrics from empty snapshots list")

    initial_val = snapshots[0].total_value
    final_val = snapshots[-1].total_value
    n_sessions = len(snapshots)

    total_return = (final_val - initial_val) / initial_val if initial_val > 0 else 0.0

    # Values series
    val_series = pd.Series([s.total_value for s in snapshots])
    dates = pd.to_datetime([s.as_of_date for s in snapshots])
    val_series.index = dates

    # Daily returns
    daily_returns = pd.Series([s.daily_return for s in snapshots], index=dates)

    # Maximum Drawdown calculation
    peaks = val_series.cummax()
    drawdowns = (peaks - val_series) / peaks
    max_drawdown = float(drawdowns.max()) if not drawdowns.empty else 0.0

    # Annualization checks
    if n_sessions >= min_sessions_for_annualization and initial_val > 0 and final_val > 0:
        cagr = (final_val / initial_val) ** (annualization_factor / n_sessions) - 1.0
    else:
        cagr = None

    # Volatility
    if n_sessions >= 2:
        daily_std = float(daily_returns.std(ddof=1))
        annualized_vol = daily_std * math.sqrt(annualization_factor) if daily_std > 0 else 0.0
    else:
        daily_std = None
        annualized_vol = None

    # Periodic Excess Returns for Sharpe and Sortino
    daily_rf = (1.0 + risk_free_rate) ** (1.0 / annualization_factor) - 1.0
    excess_returns = daily_returns - daily_rf
    mean_excess = float(excess_returns.mean())

    # Sharpe Ratio: periodic excess return mean / daily volatility * sqrt(annualization_factor)
    if n_sessions >= 2 and daily_std is not None and daily_std > 1e-8:
        sharpe = (mean_excess / daily_std) * math.sqrt(annualization_factor)
    else:
        sharpe = None

    # Sortino Ratio: periodic excess return mean / downside deviation * sqrt(annualization_factor)
    if n_sessions >= 2 and daily_std is not None and daily_std > 1e-8:
        downside_diffs = np.minimum(0.0, excess_returns.values)
        downside_var = float(np.mean(downside_diffs**2))
        downside_dev = math.sqrt(downside_var)
        if downside_dev > 1e-8:
            sortino = (mean_excess / downside_dev) * math.sqrt(annualization_factor)
        else:
            sortino = None
    else:
        sortino = None

    # Calmar Ratio
    if cagr is not None and max_drawdown > 1e-6:
        calmar = cagr / max_drawdown
    else:
        calmar = None

    # Benchmark metrics
    bench_total_ret = None
    bench_cagr = None
    active_ret = None
    tracking_err = None
    info_ratio = None
    beta = None
    corr = None

    if benchmark_prices is not None and not benchmark_prices.empty:
        # Align benchmark series to snapshot dates
        bench_aligned = benchmark_prices.reindex(dates).ffill().bfill()
        if len(bench_aligned) >= 2 and bench_aligned.iloc[0] > 0:
            b_start = bench_aligned.iloc[0]
            b_end = bench_aligned.iloc[-1]
            bench_total_ret = float((b_end - b_start) / b_start)
            if n_sessions >= min_sessions_for_annualization and b_end > 0:
                bench_cagr = float((b_end / b_start) ** (annualization_factor / n_sessions) - 1.0)

            active_ret = total_return - bench_total_ret

            bench_returns = bench_aligned.pct_change().fillna(0.0)
            diff_returns = daily_returns - bench_returns
            mean_active = float(diff_returns.mean())
            te_std = float(diff_returns.std(ddof=1))
            tracking_err = te_std * math.sqrt(annualization_factor)

            if te_std > 1e-8:
                info_ratio = (mean_active / te_std) * math.sqrt(annualization_factor)

            b_var = float(bench_returns.var(ddof=1))
            if b_var > 1e-10:
                cov = float(np.cov(daily_returns.values, bench_returns.values)[0, 1])
                beta = cov / b_var

            p_std = float(daily_returns.std(ddof=1))
            b_std = float(bench_returns.std(ddof=1))
            if p_std > 1e-8 and b_std > 1e-8:
                corr = float(np.corrcoef(daily_returns.values, bench_returns.values)[0, 1])

    # Trade activity statistics
    total_trades = len(fills)
    total_fees = sum(f.commission_and_fees for f in fills)

    buy_volume = sum(f.gross_turnover for f in fills if f.side.value == "BUY")
    sell_volume = sum(f.gross_turnover for f in fills if f.side.value == "SELL")
    total_turnover_monetary = buy_volume + sell_volume
    avg_portfolio_value = val_series.mean() if not val_series.empty else initial_val
    turnover_ratio = (
        (total_turnover_monetary / (2.0 * avg_portfolio_value)) if avg_portfolio_value > 0 else 0.0
    )

    # Trade PnL attribution
    # First priority: use exact realized_pnl recorded on sell TradeFills
    sells_with_pnl = [
        f.realized_pnl for f in fills if f.side.value == "SELL" and f.realized_pnl is not None
    ]
    if sells_with_pnl:
        trade_pnls = sells_with_pnl
    else:
        # Fallback for synthetic trade fills: FIFO cost basis matching
        symbol_costs: dict[str, list[tuple[int, float]]] = {}
        trade_pnls = []
        for f in fills:
            if f.side.value == "BUY":
                symbol_costs.setdefault(f.symbol, []).append((f.quantity, f.executed_price))
            elif f.side.value == "SELL":
                shares_to_match = f.quantity
                cost_basis = 0.0
                matched_qty = 0
                while shares_to_match > 0 and symbol_costs.get(f.symbol):
                    lot_qty, lot_price = symbol_costs[f.symbol][0]
                    take = min(shares_to_match, lot_qty)
                    cost_basis += take * lot_price
                    matched_qty += take
                    shares_to_match -= take
                    if take == lot_qty:
                        symbol_costs[f.symbol].pop(0)
                    else:
                        symbol_costs[f.symbol][0] = (lot_qty - take, lot_price)

                if matched_qty > 0:
                    t_pnl = (f.executed_price * matched_qty) - cost_basis
                    trade_pnls.append(t_pnl)

    win_count = sum(1 for p in trade_pnls if p > 0)
    loss_count = sum(1 for p in trade_pnls if p < 0)
    closed_trades_count = len(trade_pnls)
    win_rate = (win_count / closed_trades_count) if closed_trades_count > 0 else None
    avg_pnl = (sum(trade_pnls) / closed_trades_count) if closed_trades_count > 0 else None

    gross_gains = sum(p for p in trade_pnls if p > 0)
    gross_losses = abs(sum(p for p in trade_pnls if p < 0))
    if gross_losses > 1e-6:
        profit_factor = gross_gains / gross_losses
    elif gross_gains > 0:
        profit_factor = float("inf")
    else:
        profit_factor = None

    return BacktestMetrics(
        initial_portfolio_value=initial_val,
        final_portfolio_value=final_val,
        total_return=total_return,
        cagr=cagr,
        annualized_volatility=annualized_vol,
        sharpe_ratio=sharpe,
        sortino_ratio=sortino,
        max_drawdown=max_drawdown,
        calmar_ratio=calmar,
        benchmark_total_return=bench_total_ret,
        benchmark_cagr=bench_cagr,
        active_return=active_ret,
        tracking_error=tracking_err,
        information_ratio=info_ratio,
        beta=beta,
        correlation=corr,
        total_trades_count=total_trades,
        winning_trades_count=win_count,
        losing_trades_count=loss_count,
        win_rate=win_rate,
        profit_factor=profit_factor,
        average_trade_pnl=avg_pnl,
        total_fees_paid=total_fees,
        total_dividends_received=total_dividends_received,
        portfolio_turnover=turnover_ratio,
        trading_sessions_count=n_sessions,
    )
