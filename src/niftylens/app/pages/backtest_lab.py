"""Page 4: Backtesting Lab — Event-Driven Strategy Simulation & Friction Modeling."""

from datetime import date, timedelta

import pandas as pd
import streamlit as st

from niftylens.app.components.disclaimers import (
    render_execution_convention_notice,
    render_survivorship_bias_warning,
    render_synthetic_data_badge,
)
from niftylens.app.components.metrics_cards import format_currency, format_number, format_pct
from niftylens.app.state import (
    determine_universe_provenance,
    get_available_symbols,
    load_market_data_for_universe,
)
from niftylens.backtesting import (
    BacktestConfig,
    BacktestEngine,
    BacktestResult,
    BuyAndHoldStrategy,
    EqualWeightPeriodicRebalanceStrategy,
    ExecutionConvention,
    RebalanceFrequency,
    ScreeningStrategy,
    TransactionCostModel,
)
from niftylens.screening import (
    CombinationMode,
    PriceAboveSmaRule,
    RankingConfiguration,
    RsiRangeRule,
    ScreenerConfiguration,
    StockScreener,
)


def render_backtest_lab_page() -> None:
    """Render Backtesting Lab with strategy configuration, cost parameters, and execution controls."""
    st.title("🧪 Backtesting Lab")
    st.caption(
        "Event-driven historical strategy simulation with realistic Indian delivery friction modeling."
    )

    render_survivorship_bias_warning()
    render_synthetic_data_badge(is_synthetic=True)

    available_symbols = get_available_symbols()
    today = date.today()
    default_start = today - timedelta(days=150)

    # Configuration Form
    with st.form("backtest_config_form"):
        st.subheader("1. Strategy Selection & Universe")
        col1, col2 = st.columns([1.5, 2.5])

        with col1:
            strategy_choice = st.selectbox(
                "Strategy Logic",
                options=[
                    "Equal-Weight Buy & Hold",
                    "Periodic Equal-Weight Rebalance",
                    "Point-in-Time Screening Momentum",
                ],
                index=0,
            )
            rebal_freq_choice = st.selectbox(
                "Rebalance Frequency",
                options=["DAILY", "WEEKLY", "MONTHLY"],
                index=1,
                help="Applies to periodic rebalance and screening momentum strategies.",
            )

        with col2:
            selected_universe = st.multiselect(
                "Asset Universe",
                options=available_symbols,
                default=available_symbols[: min(5, len(available_symbols))],
                help="Instruments available for allocation in the backtest.",
            )
            benchmark_symbol = st.selectbox(
                "Benchmark Symbol",
                options=available_symbols,
                index=0,
                help="Reference instrument for active return, tracking error, beta, and information ratio.",
            )

        st.subheader("2. Capital, Allocation & Timing Conventions")
        c1, c2, c3, c4 = st.columns(4)
        with c1:
            initial_capital = st.number_input(
                "Initial Capital (INR)",
                min_value=10_000.0,
                max_value=100_000_000.0,
                value=1_000_000.0,
                step=50_000.0,
            )
        with c2:
            cash_reserve_pct = st.slider(
                "Cash Reserve Buffer (%)",
                min_value=0.0,
                max_value=25.0,
                value=5.0,
                step=1.0,
                help="Percentage of equity held in cash as liquidity buffer for fees and slippage.",
            )
        with c3:
            max_position_pct = st.slider(
                "Max Single Position (%)",
                min_value=10.0,
                max_value=100.0,
                value=50.0,
                step=5.0,
                help="Concentration limit per instrument.",
            )
        with c4:
            exec_conv_str = st.radio(
                "Execution Convention",
                options=["NEXT_OPEN", "SAME_CLOSE"],
                index=0,
                help="NEXT_OPEN executes at T+1 open (no lookahead). SAME_CLOSE assumes Market-on-Close.",
            )

        st.subheader("3. Transaction Friction & Cost Assumptions")
        f1, f2, f3, f4 = st.columns(4)
        with f1:
            brokerage_pct = st.number_input(
                "Brokerage Rate (%)",
                min_value=0.0,
                max_value=0.50,
                value=0.03,
                step=0.01,
            )
        with f2:
            brokerage_cap = st.number_input(
                "Max Brokerage Cap (INR/order)",
                min_value=0.0,
                max_value=100.0,
                value=20.0,
                step=5.0,
            )
        with f3:
            stt_rate = st.number_input(
                "Delivery STT Rate (%)",
                min_value=0.0,
                max_value=0.50,
                value=0.10,
                step=0.01,
                help="Standard Indian equity delivery STT is 0.10% on buys and 0.10% on sells.",
            )
        with f4:
            slippage_bps = st.number_input(
                "Execution Slippage (bps)",
                min_value=0.0,
                max_value=50.0,
                value=5.0,
                step=1.0,
                help="1 bp = 0.01%. Adverse price adjustment applied on entry and exit.",
            )

        render_execution_convention_notice(exec_conv_str)

        st.subheader("4. Date Range")
        date_range = st.date_input(
            "Backtest Simulation Period",
            value=(default_start, today),
            max_value=today,
        )

        submitted = st.form_submit_button("▶️ Launch Event-Driven Backtest", type="primary")

    if submitted:
        if not selected_universe:
            st.error("Universe cannot be empty. Please select at least one symbol.")
            return

        if isinstance(date_range, (list, tuple)) and len(date_range) == 2:
            start_date, end_date = date_range
        else:
            start_date, end_date = default_start, today

        if start_date >= end_date:
            st.error("Start date must be strictly before end date.")
            return

        # 1. Load market data
        with st.spinner("Fetching canonical market observations and corporate actions..."):
            all_symbols_needed = sorted(set(selected_universe + [benchmark_symbol]))
            market_data, ca_dict = load_market_data_for_universe(
                symbols=all_symbols_needed,
                start_date=start_date,
                end_date=end_date,
            )

        if not market_data:
            st.error("No valid market data found for the selected symbols and date range.")
            return

        # Determine real vs synthetic provenance
        provenance_info = determine_universe_provenance(market_data)
        is_synthetic_run = provenance_info["is_synthetic"]

        # 2. Configure Transaction Cost Model
        cost_model = TransactionCostModel(
            brokerage_pct=float(brokerage_pct / 100.0),
            brokerage_max_per_order=float(brokerage_cap) if brokerage_cap > 0 else None,
            stt_buy_pct=float(stt_rate / 100.0),
            stt_sell_pct=float(stt_rate / 100.0),
            slippage_bps=float(slippage_bps),
        )

        # 3. Configure Backtest Engine
        exec_conv = (
            ExecutionConvention.NEXT_OPEN
            if exec_conv_str == "NEXT_OPEN"
            else ExecutionConvention.SAME_CLOSE
        )
        rebal_freq = (
            RebalanceFrequency.DAILY
            if rebal_freq_choice == "DAILY"
            else (
                RebalanceFrequency.WEEKLY
                if rebal_freq_choice == "WEEKLY"
                else RebalanceFrequency.MONTHLY
            )
        )

        cfg = BacktestConfig(
            initial_capital=float(initial_capital),
            execution_convention=exec_conv,
            rebalance_frequency=rebal_freq,
            cash_reserve_pct=float(cash_reserve_pct / 100.0),
            max_position_pct=float(max_position_pct / 100.0),
            benchmark_symbol=benchmark_symbol,
            is_synthetic=is_synthetic_run,
        )

        # 4. Instantiate Selected Strategy
        if strategy_choice == "Equal-Weight Buy & Hold":
            strategy = BuyAndHoldStrategy(symbols=selected_universe)
        elif strategy_choice == "Periodic Equal-Weight Rebalance":
            strategy = EqualWeightPeriodicRebalanceStrategy(
                symbols=selected_universe,
                rebalance_frequency=rebal_freq,
            )
        else:
            # Screening Momentum Strategy
            screener_cfg = ScreenerConfiguration(
                rules=[
                    PriceAboveSmaRule(window=20, min_ratio=1.0),
                    RsiRangeRule(min_rsi=40.0, max_rsi=75.0, window=14),
                ],
                combination_mode=CombinationMode.AND,
                ranking_config=RankingConfiguration(
                    weights={"momentum_score": 0.60, "trend_score": 0.40},
                ),
            )
            screener = StockScreener(screener_cfg)
            strategy = ScreeningStrategy(
                screener=screener,
                universe_symbols=selected_universe,
                top_k=min(3, len(selected_universe)),
                rebalance_frequency=rebal_freq,
            )

        # Collect benchmark series
        bench_df = market_data.get(benchmark_symbol)
        bench_series = None
        if bench_df is not None and not bench_df.empty:
            bench_df = bench_df.sort_values("trade_date").reset_index(drop=True)
            bench_series = pd.Series(
                bench_df["close"].values,
                index=pd.to_datetime(bench_df["trade_date"]),
            )

        # Flat corporate actions list
        all_cas = [ca for cas in ca_dict.values() for ca in cas]

        # 5. Execute Backtest Simulation
        with st.spinner("Running event-driven simulation across trading sessions..."):
            engine = BacktestEngine(
                strategy=strategy,
                config=cfg,
                cost_model=cost_model,
                corporate_actions=all_cas,
                benchmark_series=bench_series,
            )
            portfolio = engine.run(market_data)

            # Assemble complete reporting result
            result = BacktestResult.from_run(
                strategy_name=strategy_choice,
                config=cfg,
                portfolio=portfolio,
                benchmark_series=bench_series,
                universe_symbols=selected_universe,
            )
            st.session_state["backtest_result"] = result

        st.success(
            "✅ Backtest simulation completed successfully! Navigate to 'Performance Analysis' or 'Trade Ledger' to inspect tear-sheets."
        )

    # Render summary of current active run if present
    res: BacktestResult | None = st.session_state.get("backtest_result")
    if res is not None:
        st.divider()
        st.subheader("📌 Latest Backtest Run Overview")
        render_synthetic_data_badge(
            is_synthetic=res.config.is_synthetic,
            source_label=res.provenance.get("data_source_disclaimer"),
        )
        p_col1, p_col2, p_col3, p_col4 = st.columns(4)
        with p_col1:
            st.metric("Strategy", res.strategy_name)
        with p_col2:
            st.metric("Final Equity", format_currency(res.metrics.final_portfolio_value))
        with p_col3:
            st.metric("Total Return", format_pct(res.metrics.total_return))
        with p_col4:
            st.metric("Sharpe Ratio", format_number(res.metrics.sharpe_ratio))

        # Cash reconciliation proof
        is_rec, diff = res.portfolio.reconcile_cash()
        if is_rec:
            st.caption(
                f"🛡️ **Cash Accounting Reconciled:** Exact balance matches across all executions (Discrepancy: ₹{diff:.6f})."
            )
        else:
            st.error(f"Cash reconciliation discrepancy detected: ₹{diff:.4f}")
