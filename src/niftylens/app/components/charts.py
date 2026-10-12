"""Interactive Plotly charting components for market exploration and backtest tear-sheets."""

from collections.abc import Sequence
from typing import Any

import numpy as np
import pandas as pd
import plotly.graph_objects as go
from plotly.subplots import make_subplots


def plot_ohlcv_with_indicators(
    df: pd.DataFrame,
    symbol: str,
    price_basis: str = "close",
    indicators: dict[str, pd.Series | pd.DataFrame] | None = None,
    corporate_actions: list[Any] | None = None,
) -> go.Figure:
    """Create interactive Candlestick and Volume chart with technical overlays and corporate action markers."""
    if df.empty:
        fig = go.Figure()
        fig.update_layout(title=f"No market data available for {symbol}")
        return fig

    indicators = indicators or {}
    fig = make_subplots(
        rows=2,
        cols=1,
        shared_xaxes=True,
        vertical_spacing=0.04,
        row_heights=[0.75, 0.25],
        subplot_titles=[f"{symbol} — Price & Indicator Overlays", "Trading Volume"],
    )

    dates = pd.to_datetime(df["trade_date"])

    # 1. Candlestick Main Plot
    open_col = "adj_open" if price_basis == "adj_close" and "adj_open" in df.columns else "open"
    high_col = "adj_high" if price_basis == "adj_close" and "adj_high" in df.columns else "high"
    low_col = "adj_low" if price_basis == "adj_close" and "adj_low" in df.columns else "low"
    close_col = price_basis if price_basis in df.columns else "close"

    fig.add_trace(
        go.Candlestick(
            x=dates,
            open=df[open_col],
            high=df[high_col],
            low=df[low_col],
            close=df[close_col],
            name=f"{symbol} ({price_basis})",
            increasing_line_color="#26a69a",
            decreasing_line_color="#ef5350",
        ),
        row=1,
        col=1,
    )

    # 2. Technical Indicator Overlays
    colors = {
        "SMA_20": "#2196f3",
        "SMA_50": "#ff9800",
        "EMA_20": "#9c27b0",
        "BB_Upper": "rgba(100, 150, 240, 0.4)",
        "BB_Lower": "rgba(100, 150, 240, 0.4)",
        "BB_Middle": "#607d8b",
    }

    for name, series in indicators.items():
        if isinstance(series, pd.Series) and not series.empty:
            color = colors.get(name, "#78909c")
            fig.add_trace(
                go.Scatter(
                    x=dates,
                    y=series.values,
                    mode="lines",
                    name=name,
                    line={"width": 1.5, "color": color},
                ),
                row=1,
                col=1,
            )
        elif isinstance(series, pd.DataFrame):
            # E.g. Bollinger Bands with bands shading
            if "upper_band" in series.columns and "lower_band" in series.columns:
                fig.add_trace(
                    go.Scatter(
                        x=dates,
                        y=series["upper_band"].values,
                        mode="lines",
                        line={"color": "rgba(150,150,200,0.3)", "width": 1},
                        name="BB Upper",
                        showlegend=False,
                    ),
                    row=1,
                    col=1,
                )
                fig.add_trace(
                    go.Scatter(
                        x=dates,
                        y=series["lower_band"].values,
                        mode="lines",
                        line={"color": "rgba(150,150,200,0.3)", "width": 1},
                        fill="tonexty",
                        fillcolor="rgba(100, 150, 255, 0.08)",
                        name="Bollinger Band",
                    ),
                    row=1,
                    col=1,
                )
            if "middle_band" in series.columns:
                fig.add_trace(
                    go.Scatter(
                        x=dates,
                        y=series["middle_band"].values,
                        mode="lines",
                        line={"color": "#607d8b", "width": 1.2, "dash": "dash"},
                        name="BB Middle (SMA)",
                    ),
                    row=1,
                    col=1,
                )

    # 3. Corporate Action Event Markers
    if corporate_actions:
        for ca in corporate_actions:
            ex_d = pd.to_datetime(ca.ex_date)
            # Find closest price on or near ex_date
            matching = df[df["trade_date"] == ca.ex_date]
            y_pos = matching[close_col].iloc[0] if not matching.empty else df[close_col].mean()

            if hasattr(ca, "dividend_amount") and ca.dividend_amount:
                desc = f"{ca.action_type}: ₹{ca.dividend_amount}"
            else:
                num = getattr(ca, "ratio_numerator", 1)
                den = getattr(ca, "ratio_denominator", 1)
                desc = f"{ca.action_type}: {num}:{den}"
            fig.add_annotation(
                x=ex_d,
                y=y_pos,
                text=f"📌 {ca.action_type}",
                hovertext=desc,
                showarrow=True,
                arrowhead=2,
                arrowsize=1,
                arrowwidth=1.5,
                arrowcolor="#e91e63",
                ax=0,
                ay=-35,
                bgcolor="#fff",
                bordercolor="#e91e63",
                borderwidth=1,
                row=1,
                col=1,
            )

    # 4. Volume Bar Chart
    vol_col = (
        "adj_volume" if price_basis == "adj_close" and "adj_volume" in df.columns else "volume"
    )
    vol_colors = [
        "#26a69a" if c >= o else "#ef5350" for o, c in zip(df[open_col], df[close_col], strict=True)
    ]
    fig.add_trace(
        go.Bar(
            x=dates,
            y=df[vol_col],
            name="Volume",
            marker_color=vol_colors,
            opacity=0.8,
        ),
        row=2,
        col=1,
    )

    fig.update_layout(
        xaxis_rangeslider_visible=False,
        height=620,
        margin={"l": 40, "r": 40, "t": 50, "b": 30},
        legend={"orientation": "h", "yanchor": "bottom", "y": 1.02, "xanchor": "right", "x": 1},
        template="plotly_white",
    )
    return fig


def plot_rsi_oscillator(rsi_series: pd.Series, dates: Sequence[Any]) -> go.Figure:
    """Plot Wilder's Relative Strength Index with standard 70/30 boundary lines."""
    dt = pd.to_datetime(dates)
    fig = go.Figure()

    fig.add_trace(
        go.Scatter(
            x=dt,
            y=rsi_series.values,
            mode="lines",
            name="RSI (14)",
            line={"color": "#673ab7", "width": 1.8},
        )
    )

    # Overbought / Oversold threshold lines
    fig.add_hline(y=70, line_dash="dash", line_color="#ef5350", annotation_text="Overbought (70)")
    fig.add_hline(y=30, line_dash="dash", line_color="#26a69a", annotation_text="Oversold (30)")
    fig.add_hrect(y0=30, y1=70, fillcolor="rgba(103, 58, 183, 0.05)", line_width=0)

    fig.update_layout(
        title="Relative Strength Index (RSI)",
        yaxis={"range": [0, 100], "title": "RSI"},
        height=260,
        margin={"l": 40, "r": 40, "t": 40, "b": 30},
        template="plotly_white",
    )
    return fig


def plot_macd_oscillator(macd_df: pd.DataFrame, dates: Sequence[Any]) -> go.Figure:
    """Plot Moving Average Convergence Divergence with histogram and signal line."""
    dt = pd.to_datetime(dates)
    fig = go.Figure()

    fig.add_trace(
        go.Scatter(
            x=dt,
            y=macd_df["macd_line"],
            name="MACD Line (12, 26)",
            line={"color": "#1976d2", "width": 1.5},
        )
    )
    fig.add_trace(
        go.Scatter(
            x=dt,
            y=macd_df["signal_line"],
            name="Signal Line (9)",
            line={"color": "#f57c00", "width": 1.5},
        )
    )

    hist_colors = ["#26a69a" if val >= 0 else "#ef5350" for val in macd_df["histogram"].fillna(0)]
    fig.add_trace(
        go.Bar(
            x=dt,
            y=macd_df["histogram"],
            name="Histogram",
            marker_color=hist_colors,
            opacity=0.7,
        )
    )

    fig.update_layout(
        title="MACD (12, 26, 9)",
        height=260,
        margin={"l": 40, "r": 40, "t": 40, "b": 30},
        template="plotly_white",
    )
    return fig


def plot_equity_curve_and_benchmark(
    equity_df: pd.DataFrame,
    benchmark_series: pd.Series | None = None,
    strategy_name: str = "Strategy",
) -> go.Figure:
    """Plot cumulative strategy portfolio equity against normalized benchmark series."""
    fig = go.Figure()
    dates = pd.to_datetime(equity_df["trade_date"])

    # Strategy Equity
    fig.add_trace(
        go.Scatter(
            x=dates,
            y=equity_df["total_value"],
            mode="lines",
            name=f"{strategy_name} (Total Value)",
            line={"color": "#1565c0", "width": 2.5},
        )
    )

    # Cash component area
    fig.add_trace(
        go.Scatter(
            x=dates,
            y=equity_df["cash"],
            mode="lines",
            name="Cash Balance",
            line={"color": "#90a4ae", "width": 1, "dash": "dot"},
        )
    )

    # Benchmark aligned and re-scaled to initial strategy capital
    if benchmark_series is not None and not benchmark_series.empty:
        bench_aligned = benchmark_series.reindex(dates).ffill().bfill()
        if len(bench_aligned) > 0 and bench_aligned.iloc[0] > 0:
            initial_cap = equity_df["total_value"].iloc[0]
            scaled_bench = (bench_aligned / bench_aligned.iloc[0]) * initial_cap
            fig.add_trace(
                go.Scatter(
                    x=dates,
                    y=scaled_bench,
                    mode="lines",
                    name="Benchmark (Re-scaled to Initial Capital)",
                    line={"color": "#ff9800", "width": 1.8, "dash": "dash"},
                )
            )

    fig.update_layout(
        title="Cumulative Portfolio Equity vs. Benchmark",
        xaxis_title="Trading Session Date",
        yaxis_title="Portfolio Valuation (INR)",
        height=450,
        margin={"l": 40, "r": 40, "t": 40, "b": 30},
        legend={"orientation": "h", "yanchor": "bottom", "y": 1.02, "xanchor": "right", "x": 1},
        template="plotly_white",
    )
    return fig


def plot_drawdown_underwater(equity_df: pd.DataFrame) -> go.Figure:
    """Plot underwater drawdown curve indicating peak-to-trough decline over time."""
    fig = go.Figure()
    dates = pd.to_datetime(equity_df["trade_date"])
    peaks = equity_df["total_value"].cummax()
    drawdowns = (equity_df["total_value"] - peaks) / peaks * 100.0

    fig.add_trace(
        go.Scatter(
            x=dates,
            y=drawdowns,
            mode="lines",
            name="Drawdown %",
            line={"color": "#d32f2f", "width": 1.5},
            fill="tozeroy",
            fillcolor="rgba(211, 47, 47, 0.15)",
        )
    )

    fig.update_layout(
        title="Portfolio Underwater Drawdown Curve",
        xaxis_title="Trading Session Date",
        yaxis_title="Drawdown (%)",
        yaxis={"ticksuffix": "%"},
        height=280,
        margin={"l": 40, "r": 40, "t": 40, "b": 30},
        template="plotly_white",
    )
    return fig


def plot_monthly_returns_heatmap(snapshots_df: pd.DataFrame) -> go.Figure | None:
    """Create monthly returns matrix table from daily portfolio snapshots."""
    if len(snapshots_df) < 20:
        return None

    df = snapshots_df.copy()
    df["dt"] = pd.to_datetime(df["trade_date"])
    df.set_index("dt", inplace=True)
    df.sort_index(inplace=True)

    # Monthly return: (last_val - first_val) / first_val
    monthly = df["total_value"].resample("ME").last().pct_change().dropna()
    if monthly.empty:
        return None

    table_data = pd.DataFrame(
        {
            "Year": monthly.index.year,
            "Month": monthly.index.strftime("%b"),
            "Return": monthly.values * 100.0,
        }
    )

    pivot = table_data.pivot(index="Year", columns="Month", values="Return")
    months_order = [
        "Jan",
        "Feb",
        "Mar",
        "Apr",
        "May",
        "Jun",
        "Jul",
        "Aug",
        "Sep",
        "Oct",
        "Nov",
        "Dec",
    ]
    cols_present = [m for m in months_order if m in pivot.columns]
    pivot = pivot[cols_present]

    fig = go.Figure(
        data=go.Heatmap(
            z=pivot.values,
            x=pivot.columns,
            y=pivot.index,
            colorscale="RdYlGn",
            text=np.round(pivot.values, 2),
            texttemplate="%{text}%",
            textfont={"size": 11},
            colorbar={"title": "Return %"},
        )
    )
    fig.update_layout(
        title="Monthly Strategy Returns (%)",
        height=260,
        margin={"l": 40, "r": 40, "t": 40, "b": 30},
        template="plotly_white",
    )
    return fig
