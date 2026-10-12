import pandas as pd
import streamlit as st

from niftylens.backtesting.metrics import BacktestMetrics


def format_pct(val: float | None, precision: int = 2) -> str:
    """Format decimal fraction as percentage string, or return N/A if None or NaN."""
    if val is None or pd.isna(val):
        return "N/A"
    return f"{val * 100:.{precision}f}%"


def format_currency(val: float | None, symbol: str = "₹") -> str:
    """Format rupee currency with commas, or return N/A if None or NaN."""
    if val is None or pd.isna(val):
        return "N/A"
    return f"{symbol}{val:,.2f}"


def format_number(val: float | None, precision: int = 2) -> str:
    """Format numeric value with precision, or return N/A if None or NaN."""
    if val is None or pd.isna(val):
        return "N/A"
    return f"{val:.{precision}f}"


def render_backtest_summary_metrics(metrics: BacktestMetrics) -> None:
    """Render comprehensive multi-column tear-sheet metrics display."""
    st.subheader("📊 Key Performance & Risk Metrics")

    col1, col2, col3, col4 = st.columns(4)
    with col1:
        st.metric("Total Return", format_pct(metrics.total_return))
        st.metric("Sharpe Ratio (Rf=6%)", format_number(metrics.sharpe_ratio))
        st.metric("Benchmark Return", format_pct(metrics.benchmark_total_return))
        st.metric("Total Trades", str(metrics.total_trades_count))

    with col2:
        st.metric("CAGR", format_pct(metrics.cagr))
        st.metric("Sortino Ratio", format_number(metrics.sortino_ratio))
        st.metric("Active Return", format_pct(metrics.active_return))
        st.metric("Win Rate", format_pct(metrics.win_rate))

    with col3:
        st.metric("Annualized Volatility", format_pct(metrics.annualized_volatility))
        st.metric("Max Drawdown", format_pct(metrics.max_drawdown))
        st.metric("Tracking Error", format_pct(metrics.tracking_error))
        st.metric("Profit Factor", format_number(metrics.profit_factor))

    with col4:
        st.metric("Calmar Ratio", format_number(metrics.calmar_ratio))
        st.metric("Portfolio Turnover", format_number(metrics.portfolio_turnover))
        st.metric("Information Ratio", format_number(metrics.information_ratio))
        st.metric("Total Costs Paid", format_currency(metrics.total_fees_paid))


def render_metric_table(metrics: BacktestMetrics) -> None:
    """Render structured key-value table for complete metric breakdown."""
    data = [
        {
            "Category": "Returns",
            "Metric": "Initial Portfolio Value",
            "Value": format_currency(metrics.initial_portfolio_value),
        },
        {
            "Category": "Returns",
            "Metric": "Final Portfolio Value",
            "Value": format_currency(metrics.final_portfolio_value),
        },
        {
            "Category": "Returns",
            "Metric": "Total Cumulative Return",
            "Value": format_pct(metrics.total_return),
        },
        {
            "Category": "Returns",
            "Metric": "CAGR (Compounded Annual)",
            "Value": format_pct(metrics.cagr),
        },
        {
            "Category": "Risk",
            "Metric": "Annualized Volatility",
            "Value": format_pct(metrics.annualized_volatility),
        },
        {
            "Category": "Risk",
            "Metric": "Sharpe Ratio (Periodic excess)",
            "Value": format_number(metrics.sharpe_ratio),
        },
        {
            "Category": "Risk",
            "Metric": "Sortino Ratio (Downside excess)",
            "Value": format_number(metrics.sortino_ratio),
        },
        {
            "Category": "Risk",
            "Metric": "Maximum Drawdown",
            "Value": format_pct(metrics.max_drawdown),
        },
        {
            "Category": "Risk",
            "Metric": "Calmar Ratio",
            "Value": format_number(metrics.calmar_ratio),
        },
        {
            "Category": "Benchmark",
            "Metric": "Benchmark Total Return",
            "Value": format_pct(metrics.benchmark_total_return),
        },
        {
            "Category": "Benchmark",
            "Metric": "Benchmark CAGR",
            "Value": format_pct(metrics.benchmark_cagr),
        },
        {
            "Category": "Benchmark",
            "Metric": "Active Return (Alpha)",
            "Value": format_pct(metrics.active_return),
        },
        {
            "Category": "Benchmark",
            "Metric": "Annualized Tracking Error",
            "Value": format_pct(metrics.tracking_error),
        },
        {
            "Category": "Benchmark",
            "Metric": "Information Ratio",
            "Value": format_number(metrics.information_ratio),
        },
        {"Category": "Benchmark", "Metric": "Portfolio Beta", "Value": format_number(metrics.beta)},
        {
            "Category": "Benchmark",
            "Metric": "Benchmark Correlation",
            "Value": format_number(metrics.correlation),
        },
        {
            "Category": "Trading",
            "Metric": "Total Trades Executed",
            "Value": str(metrics.total_trades_count),
        },
        {
            "Category": "Trading",
            "Metric": "Winning Trades Count",
            "Value": str(metrics.winning_trades_count),
        },
        {
            "Category": "Trading",
            "Metric": "Losing Trades Count",
            "Value": str(metrics.losing_trades_count),
        },
        {"Category": "Trading", "Metric": "Win Rate (%)", "Value": format_pct(metrics.win_rate)},
        {
            "Category": "Trading",
            "Metric": "Profit Factor",
            "Value": format_number(metrics.profit_factor),
        },
        {
            "Category": "Trading",
            "Metric": "Average Trade P&L",
            "Value": format_currency(metrics.average_trade_pnl),
        },
        {
            "Category": "Trading",
            "Metric": "Portfolio Turnover Ratio",
            "Value": format_number(metrics.portfolio_turnover),
        },
        {
            "Category": "Cash & Frictions",
            "Metric": "Total Commission & Fees",
            "Value": format_currency(metrics.total_fees_paid),
        },
        {
            "Category": "Cash & Frictions",
            "Metric": "Total Dividends Received",
            "Value": format_currency(metrics.total_dividends_received),
        },
        {
            "Category": "Sample",
            "Metric": "Trading Sessions Count",
            "Value": str(metrics.trading_sessions_count),
        },
    ]
    st.dataframe(data, use_container_width=True, hide_index=True)
