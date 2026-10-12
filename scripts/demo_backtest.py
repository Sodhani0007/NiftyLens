# ruff: noqa: E402
"""NiftyLens Phase 6 Event-Driven Backtesting & Portfolio Accounting Demo.

DISCLAIMER:
All instruments and market data in this demonstration are strictly SYNTHETIC fixtures
generated for algorithmic validation and research software engineering demonstration.
These outputs do not constitute investment recommendations or trading signals.
Historical index constituents are not modeled; survivorship-bias-free backtesting
cannot be claimed.

Demonstration Workflow:
1. Generates synthetic multi-asset Indian equity market data (100 sessions).
2. Incorporates corporate action events (Stock Split and Cash Dividend).
3. Configures execution convention: NEXT_OPEN (signal at T close -> executed at T+1 Open).
4. Runs two comparative strategies:
   a. Buy-and-Hold Benchmark Strategy
   b. Screening-Driven Trend & Momentum Strategy (rebalancing periodically via Phase 5 screener)
5. Simulates realistic Indian delivery costs (brokerage, STT, stamp duty, exchange fee, GST, slippage).
6. Displays complete performance & risk metrics, trade attribution, and cash reconciliation.
"""

import sys
from pathlib import Path

# Ensure project root and src are in sys.path
root_dir = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(root_dir))
sys.path.insert(0, str(root_dir / "src"))

import numpy as np
import pandas as pd

from niftylens.backtesting import (
    BacktestConfig,
    BacktestEngine,
    BacktestResult,
    BuyAndHoldStrategy,
    ExecutionConvention,
    RebalanceFrequency,
    ScreeningStrategy,
    TransactionCostModel,
)
from niftylens.common.types import CorporateActionType
from niftylens.etl.corporate_actions import CorporateActionEvent
from niftylens.screening import (
    CombinationMode,
    PriceAboveSmaRule,
    RsiRangeRule,
    ScreenerConfiguration,
    StockScreener,
)


def _generate_synthetic_universe(n_days: int = 100) -> dict[str, pd.DataFrame]:
    """Generate deterministic synthetic market data across 4 equities."""
    dates = pd.date_range("2024-01-01", periods=n_days, freq="B").date.tolist()
    np.random.seed(42)

    symbols_params = {
        "ALPHA_TECH": {"base": 1200.0, "drift": 0.0020, "vol": 0.012},  # Strong uptrend
        "BETA_ENG": {"base": 800.0, "drift": 0.0010, "vol": 0.015},  # Moderate uptrend
        "GAMMA_POWER": {"base": 450.0, "drift": -0.0015, "vol": 0.020},  # Downtrend
        "DELTA_PHARMA": {"base": 600.0, "drift": 0.0005, "vol": 0.010},  # Low vol sideways
    }

    universe = {}
    for sym, params in symbols_params.items():
        prices = [params["base"]]
        for _ in range(1, n_days):
            shock = np.random.normal(params["drift"], params["vol"])
            p = prices[-1] * (1.0 + shock)
            prices.append(max(p, 5.0))

        opens = [prices[0]] + [
            prices[i - 1] * (1.0 + np.random.normal(0, 0.003)) for i in range(1, n_days)
        ]
        highs = [
            max(o, c) * (1.0 + abs(np.random.normal(0, 0.005)))
            for o, c in zip(opens, prices, strict=True)
        ]
        lows = [
            min(o, c) * (1.0 - abs(np.random.normal(0, 0.005)))
            for o, c in zip(opens, prices, strict=True)
        ]
        volumes = [int(abs(np.random.normal(500_000, 50_000))) for _ in range(n_days)]

        df = pd.DataFrame(
            {
                "trade_date": dates,
                "open": [round(x, 2) for x in opens],
                "high": [round(x, 2) for x in highs],
                "low": [round(x, 2) for x in lows],
                "close": [round(x, 2) for x in prices],
                "volume": volumes,
                "adj_close": [round(x, 2) for x in prices],
            }
        )
        universe[sym] = df

    return universe


def run_demonstration() -> None:
    print("=" * 80)
    print("NIFTYLENS PHASE 6: EVENT-DRIVEN BACKTESTING & PORTFOLIO ACCOUNTING")
    print("=" * 80)

    market_data = _generate_synthetic_universe(n_days=100)
    symbols = list(market_data.keys())
    dates = market_data[symbols[0]]["trade_date"].tolist()

    print(f"Loaded {len(symbols)} synthetic assets across {len(dates)} trading sessions:")
    print(f"Date Range: {dates[0]} to {dates[-1]}")
    print(f"Universe: {', '.join(symbols)}")
    print()

    # Corporate Actions
    corporate_actions = [
        # Stock split on ALPHA_TECH on day 35: 1:2 split
        CorporateActionEvent(
            symbol="ALPHA_TECH",
            action_type=CorporateActionType.SPLIT,
            ex_date=dates[35],
            ratio_numerator=2.0,
            ratio_denominator=1.0,
        ),
        # Cash dividend on BETA_ENG on day 50: INR 25 / share
        CorporateActionEvent(
            symbol="BETA_ENG",
            action_type=CorporateActionType.DIVIDEND,
            ex_date=dates[50],
            dividend_amount=25.0,
        ),
    ]

    cost_model = TransactionCostModel.standard_indian_delivery()
    print("Transaction Cost Model:")
    print(
        f"  - Delivery Brokerage: {cost_model.brokerage_pct * 100:.2f}% (max INR {cost_model.brokerage_max_per_order})"
    )
    print(
        f"  - STT: {cost_model.stt_buy_pct * 100:.2f}% Buy, {cost_model.stt_sell_pct * 100:.2f}% Sell"
    )
    print(f"  - Execution Slippage: {cost_model.slippage_bps:.1f} bps (applied adversely)")
    print()

    config = BacktestConfig(
        initial_capital=1_000_000.0,
        cash_reserve_pct=0.02,
        max_position_pct=0.40,
        max_positions=3,
        execution_convention=ExecutionConvention.NEXT_OPEN,
        rebalance_frequency=RebalanceFrequency.PERIODIC_SESSIONS,
        rebalance_interval_sessions=20,
        is_synthetic=True,
    )

    # 1. Strategy A: Buy-and-Hold Benchmark
    print(">>> Running Strategy 1: Equal-Weight Buy-and-Hold Benchmark...")
    strat_bh = BuyAndHoldStrategy(symbols=symbols, name="BuyAndHoldBenchmark")
    engine_bh = BacktestEngine(
        strategy=strat_bh,
        config=config,
        cost_model=cost_model,
        corporate_actions=corporate_actions,
    )
    p_bh = engine_bh.run(market_data)
    res_bh = BacktestResult.from_run("BuyAndHold", config, p_bh, universe_symbols=symbols)

    # 2. Strategy B: Phase 5 Screening Momentum Strategy
    print(">>> Running Strategy 2: Point-in-Time Screening Momentum Strategy...")
    screener_cfg = ScreenerConfiguration(
        rules=[
            PriceAboveSmaRule(window=10),
            RsiRangeRule(min_rsi=40.0, max_rsi=80.0, period=14),
        ],
        combination_mode=CombinationMode.AND,
    )
    screener = StockScreener(screener_cfg)
    strat_screen = ScreeningStrategy(
        screener=screener,
        max_holdings=2,
        max_position_pct=0.40,
        name="Phase5_MomentumScreening",
    )

    engine_screen = BacktestEngine(
        strategy=strat_screen,
        config=config,
        cost_model=cost_model,
        corporate_actions=corporate_actions,
    )
    p_screen = engine_screen.run(market_data)
    res_screen = BacktestResult.from_run(
        "ScreeningMomentum", config, p_screen, universe_symbols=symbols
    )

    # Display Comparative Performance
    print("\n" + "=" * 80)
    print("BACKTEST COMPARATIVE RESULTS (NEXT_OPEN EXECUTION)")
    print("=" * 80)

    m_bh = res_bh.metrics.to_dict()
    m_sc = res_screen.metrics.to_dict()

    metrics_to_show = [
        ("Initial Capital (INR)", "initial_portfolio_value"),
        ("Final Portfolio Value (INR)", "final_portfolio_value"),
        ("Cumulative Return (%)", "total_return"),
        ("CAGR (Annualized %)", "cagr"),
        ("Annualized Volatility (%)", "annualized_volatility"),
        ("Sharpe Ratio (Rf=6%)", "sharpe_ratio"),
        ("Sortino Ratio", "sortino_ratio"),
        ("Maximum Drawdown (%)", "max_drawdown"),
        ("Calmar Ratio", "calmar_ratio"),
        ("Total Trades Count", "total_trades_count"),
        ("Winning Trades Count", "winning_trades_count"),
        ("Win Rate (%)", "win_rate"),
        ("Total Transaction Costs (INR)", "total_fees_paid"),
        ("Total Dividends Received (INR)", "total_dividends_received"),
        ("Portfolio Turnover", "portfolio_turnover"),
    ]

    header = f"{'Metric':<32} | {'Buy & Hold':<20} | {'Screening Strategy':<20}"
    print(header)
    print("-" * len(header))
    for label, key in metrics_to_show:
        v_bh = m_bh.get(key)
        v_sc = m_sc.get(key)

        def fmt(val: float | int | None, metric_key: str = key) -> str:
            if val is None:
                return "N/A"
            if isinstance(val, float):
                if (
                    "return" in metric_key
                    or "cagr" in metric_key
                    or "volatility" in metric_key
                    or "drawdown" in metric_key
                    or "rate" in metric_key
                ):
                    return f"{val * 100:.2f}%"
                return f"{val:,.2f}"
            return str(val)

        print(f"{label:<32} | {fmt(v_bh):<20} | {fmt(v_sc):<20}")

    print("=" * 80)
    # Cash reconciliation audit
    rec_bh, diff_bh = p_bh.reconcile_cash()
    rec_sc, diff_sc = p_screen.reconcile_cash()
    print(f"Buy & Hold Cash Reconciled: {rec_bh} (Discrepancy: INR {diff_bh:.6f})")
    print(f"Screening Cash Reconciled:  {rec_sc} (Discrepancy: INR {diff_sc:.6f})")
    print()
    print("Corporate Action Log (Screening Strategy):")
    for event in p_screen.corporate_action_log:
        print(f"  - [{event['date']}] {event['symbol']} {event['action_type']} -> {event}")
    print()
    print("SUCCESS: Phase 6 Backtesting Demonstration Completed Deterministically.")


if __name__ == "__main__":
    run_demonstration()
