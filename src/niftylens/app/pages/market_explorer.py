"""Page 2: Market Explorer — Interactive Charting, Indicators, and Corporate Actions."""

from datetime import date, timedelta
from typing import Any

import pandas as pd
import streamlit as st

from niftylens.analytics import (
    calculate_annualized_volatility,
    calculate_bollinger_bands,
    calculate_ema,
    calculate_macd,
    calculate_max_drawdown,
    calculate_rsi,
    calculate_sma,
    calculate_total_period_return,
)
from niftylens.app.components.charts import (
    plot_macd_oscillator,
    plot_ohlcv_with_indicators,
    plot_rsi_oscillator,
)
from niftylens.app.components.disclaimers import (
    render_data_trust_badge,
    render_synthetic_data_badge,
)
from niftylens.app.components.metrics_cards import format_currency, format_pct
from niftylens.app.state import (
    get_available_symbols,
    load_market_data_for_universe,
)


def render_market_explorer_page() -> None:
    """Render interactive market exploration charts, indicator overlays, and corporate action markers."""
    st.title("📈 Market Explorer")
    st.caption(
        "Inspect OHLCV time series, analyze technical factors, and view corporate action adjustments."
    )

    available_symbols = get_available_symbols()
    if not available_symbols:
        st.warning("No instruments available. Please seed the database from the Overview page.")
        return

    # Sidebar / Top controls
    ctrl_col1, ctrl_col2, ctrl_col3 = st.columns([1.5, 2, 2.5])
    with ctrl_col1:
        selected_symbol = st.selectbox("Select Instrument", available_symbols, index=0)

    # Date range defaults
    today = date.today()
    default_start = today - timedelta(days=150)

    with ctrl_col2:
        date_range = st.date_input(
            "Observation Window",
            value=(default_start, today),
            max_value=today,
        )

    with ctrl_col3:
        price_basis = st.radio(
            "Price Basis",
            options=["close", "adj_close"],
            format_func=lambda x: (
                "Unadjusted Raw Close (Market Trading Price)"
                if x == "close"
                else "Adjusted Close (Total Return Adjusted Series)"
            ),
            horizontal=True,
            help="Unadjusted shows actual market trades. Adjusted backward-adjusts for splits and dividends.",
        )

    if isinstance(date_range, (list, tuple)) and len(date_range) == 2:
        start_d, end_d = date_range
    else:
        start_d, end_d = default_start, today

    # Indicator options
    with st.expander("⚙️ Technical Indicator Overlays & Parameters", expanded=False):
        c1, c2, c3, c4 = st.columns(4)
        with c1:
            show_sma20 = st.checkbox("SMA (20-day)", value=True)
            show_sma50 = st.checkbox("SMA (50-day)", value=False)
        with c2:
            show_ema20 = st.checkbox("EMA (20-day)", value=False)
            show_bb = st.checkbox("Bollinger Bands (20, 2σ)", value=False)
        with c3:
            show_rsi = st.checkbox("RSI (14-day)", value=True)
        with c4:
            show_macd = st.checkbox("MACD (12, 26, 9)", value=False)

    # Load market data
    with st.spinner(f"Loading market observations for {selected_symbol}..."):
        market_data, ca_dict = load_market_data_for_universe(
            symbols=[selected_symbol],
            start_date=start_d,
            end_date=end_d,
            price_basis=price_basis,
        )

    df = market_data.get(selected_symbol, pd.DataFrame())
    cas = ca_dict.get(selected_symbol, [])

    if df.empty or len(df) < 2:
        st.error(f"Insufficient trading sessions found for {selected_symbol} in selected window.")
        return

    is_real = not df.empty and "source" in df.columns and (df["source"] == "YAHOO_FINANCE").any()
    render_synthetic_data_badge(
        is_synthetic=not is_real,
        source_label="Yahoo Finance (NSE)" if is_real else "Synthetic Fixture",
    )
    trust_status = "UNRESOLVED" if is_real else "NOT_CHECKED"
    trust_details = f"Scope: {selected_symbol} ({start_d} to {end_d}). " + (
        "Data from Yahoo Finance. Historical reference dataset unauthenticated."
        if is_real
        else "Synthetic test fixture. Internal mathematical invariants passed."
    )
    render_data_trust_badge(status=trust_status, details=trust_details)

    if cas:
        st.info(
            f"🔔 **Corporate Actions Detected:** {len(cas)} discrete event(s) applied to this series. "
            f"Ex-date: {cas[0].ex_date}, Type: {cas[0].action_type}, Notes: {cas[0].notes or 'N/A'}"
        )

    # Compute technical indicators using niftylens.analytics
    indicators: dict[str, Any] = {}
    price_col = price_basis if price_basis in df.columns else "close"

    try:
        if show_sma20:
            indicators["SMA_20"] = calculate_sma(df, window=20, price_column=price_col)
        if show_sma50:
            indicators["SMA_50"] = calculate_sma(df, window=50, price_column=price_col)
        if show_ema20:
            indicators["EMA_20"] = calculate_ema(df, span=20, price_column=price_col)
        if show_bb:
            indicators["Bollinger"] = calculate_bollinger_bands(
                df, window=20, num_std=2.0, price_column=price_col
            )
    except Exception as exc:
        st.warning(f"Could not calculate all indicators: {exc}")

    # Summary Statistics Banner
    tot_ret = calculate_total_period_return(df, price_column=price_col)
    ann_vol = calculate_annualized_volatility(df, price_column=price_col)
    mdd = calculate_max_drawdown(df, price_column=price_col)
    latest_close = df[price_col].iloc[-1]
    period_high = df["high"].max() if "high" in df.columns else df[price_col].max()
    period_low = df["low"].min() if "low" in df.columns else df[price_col].min()

    s1, s2, s3, s4, s5, s6 = st.columns(6)
    with s1:
        st.metric("Latest Price", format_currency(latest_close))
    with s2:
        st.metric("Period Return", format_pct(tot_ret))
    with s3:
        st.metric("Annualized Vol", format_pct(ann_vol))
    with s4:
        st.metric("Max Drawdown", format_pct(mdd))
    with s5:
        st.metric("Period High", format_currency(period_high))
    with s6:
        st.metric("Period Low", format_currency(period_low))

    # Render Main Candlestick Chart
    fig_main = plot_ohlcv_with_indicators(
        df=df,
        symbol=selected_symbol,
        price_basis=price_basis,
        indicators=indicators,
        corporate_actions=cas,
    )
    st.plotly_chart(fig_main, use_container_width=True)

    # Secondary Oscillators
    if show_rsi:
        try:
            rsi_series = calculate_rsi(df, period=14, price_column=price_col)
            fig_rsi = plot_rsi_oscillator(rsi_series, df["trade_date"])
            st.plotly_chart(fig_rsi, use_container_width=True)
        except Exception as exc:
            st.warning(f"RSI calculation notice: {exc}")

    if show_macd:
        try:
            macd_df = calculate_macd(
                df, fast_period=12, slow_period=26, signal_period=9, price_column=price_col
            )
            fig_macd = plot_macd_oscillator(macd_df, df["trade_date"])
            st.plotly_chart(fig_macd, use_container_width=True)
        except Exception as exc:
            st.warning(f"MACD calculation notice: {exc}")

    # Corporate Actions Table
    if cas:
        st.subheader("📌 Corporate Actions in Window")
        ca_records = [
            {
                "Ex-Date": ca.ex_date,
                "Action Type": ca.action_type,
                "Numerator": ca.ratio_numerator,
                "Denominator": ca.ratio_denominator,
                "Dividend Amount (₹)": ca.dividend_amount,
                "Synthetic": ca.is_synthetic,
                "Notes": ca.notes,
            }
            for ca in cas
        ]
        st.dataframe(ca_records, use_container_width=True, hide_index=True)
