"""Page 5: Performance Analysis — Tear-Sheets, Equity Curves, and Risk Analytics."""

import streamlit as st

from niftylens.app.components.charts import (
    plot_drawdown_underwater,
    plot_equity_curve_and_benchmark,
    plot_monthly_returns_heatmap,
)
from niftylens.app.components.disclaimers import (
    render_execution_convention_notice,
    render_survivorship_bias_warning,
    render_synthetic_data_badge,
)
from niftylens.app.components.metrics_cards import (
    render_backtest_summary_metrics,
    render_metric_table,
)
from niftylens.backtesting.reporting import BacktestResult


def render_performance_page() -> None:
    """Render comprehensive strategy performance tear-sheet, equity curves, and risk breakdown."""
    st.title("📊 Performance & Risk Analysis")
    st.caption("Quantitative tear-sheet evaluation of historical strategy backtest results.")

    render_survivorship_bias_warning()

    res: BacktestResult | None = st.session_state.get("backtest_result")
    if res is None:
        st.info(
            "ℹ️ No active backtest result found. Please launch a strategy simulation in the 'Backtesting Lab' first."
        )
        return

    render_synthetic_data_badge(
        is_synthetic=res.config.is_synthetic,
        source_label=res.provenance.get("data_source_disclaimer"),
    )

    # Strategy Provenance & Metadata Header
    with st.expander("ℹ️ Simulation Configuration & Reproducibility Metadata", expanded=True):
        m1, m2, m3, m4 = st.columns(4)
        with m1:
            st.markdown(f"**Strategy:** `{res.strategy_name}`")
            st.markdown(f"**Execution:** `{res.config.execution_convention.value}`")
        with m2:
            st.markdown(f"**Rebalance:** `{res.config.rebalance_frequency.value}`")
            st.markdown(f"**Benchmark:** `{res.config.benchmark_symbol}`")
        with m3:
            st.markdown(f"**Cash Reserve:** `{res.config.cash_reserve_pct * 100:.1f}%`")
            st.markdown(f"**Max Position:** `{res.config.max_position_pct * 100:.1f}%`")
        with m4:
            st.markdown(f"**Initial Capital:** `₹{res.config.initial_capital:,.2f}`")
            st.markdown(f"**Sessions:** `{res.metrics.trading_sessions_count}`")

        render_execution_convention_notice(res.config.execution_convention.value)

    st.divider()

    # Section 1: Key Performance Metrics Cards
    render_backtest_summary_metrics(res.metrics)

    st.divider()

    # Section 2: Interactive Equity Curve & Benchmark Plot
    equity_df = res.equity_curve
    fig_equity = plot_equity_curve_and_benchmark(
        equity_df=equity_df,
        strategy_name=res.strategy_name,
    )
    st.plotly_chart(fig_equity, use_container_width=True)

    # Section 3: Underwater Drawdown Curve
    fig_dd = plot_drawdown_underwater(equity_df)
    st.plotly_chart(fig_dd, use_container_width=True)

    # Section 4: Monthly Returns Matrix
    fig_monthly = plot_monthly_returns_heatmap(equity_df)
    if fig_monthly is not None:
        st.plotly_chart(fig_monthly, use_container_width=True)

    # Section 5: Full Metric Breakdown Table
    st.subheader("📑 Detailed Quantitative Metric Audit")
    render_metric_table(res.metrics)
