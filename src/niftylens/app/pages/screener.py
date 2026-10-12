"""Page 3: Stock Screener — Point-in-Time Filtering and Explainable Factor Ranking."""

from datetime import date, timedelta

import pandas as pd
import plotly.express as px
import streamlit as st

from niftylens.app.components.disclaimers import (
    render_survivorship_bias_warning,
    render_synthetic_data_badge,
)
from niftylens.app.state import (
    determine_universe_provenance,
    get_available_symbols,
    load_market_data_for_universe,
)
from niftylens.screening import (
    CombinationMode,
    InstrumentUniverse,
    MaxVolatilityRule,
    PositiveReturnRule,
    PriceAboveSmaRule,
    RankingConfiguration,
    RsiRangeRule,
    ScreenerConfiguration,
    SmaGoldenCrossRule,
    StockScreener,
)


def render_screener_page() -> None:
    """Render Stock Screener with interactive rule builders and explainable rankings."""
    st.title("🔍 Stock Screener & Explainable Ranking")
    st.caption(
        "Point-in-time cross-sectional filtering and transparent factor scoring for Indian equities."
    )

    render_survivorship_bias_warning()

    st.info(
        "💡 **Methodology Notice:** Screening ranks are descriptive cross-sectional sortings based on "
        "point-in-time historical data. They do NOT predict future price movements or guarantee investment returns.",
        icon="💡",
    )

    available_symbols = get_available_symbols()
    today = date.today()

    # Form / Controls
    with st.form("screener_config_form"):
        col1, col2 = st.columns(2)
        with col1:
            as_of_date = st.date_input(
                "As-of Evaluation Date (Point-in-Time)",
                value=today,
                max_value=today,
                help="Historical evaluation cutoff. Observations after this date are strictly excluded.",
            )
            comb_mode_str = st.radio(
                "Rule Combination Logic",
                options=[
                    "AND (All active rules must be satisfied)",
                    "OR (Any active rule satisfied)",
                ],
                index=0,
            )
            comb_mode = CombinationMode.AND if "AND" in comb_mode_str else CombinationMode.OR

        with col2:
            selected_universe = st.multiselect(
                "Candidate Universe",
                options=available_symbols,
                default=available_symbols[: min(8, len(available_symbols))],
                help="Select instruments to evaluate in the screening run.",
            )
            price_basis = st.selectbox(
                "Price Column Basis",
                options=["adj_close", "close"],
                format_func=lambda x: (
                    "Adjusted Close (Total Return)" if x == "adj_close" else "Unadjusted Close"
                ),
            )

        st.subheader("Filter Rules Selection")
        r_col1, r_col2, r_col3 = st.columns(3)

        with r_col1:
            enable_price_sma = st.checkbox("Price Above SMA", value=True)
            sma_window = st.number_input("SMA Window (Days)", min_value=5, max_value=200, value=20)

            enable_golden_cross = st.checkbox("SMA Golden Cross (Fast > Slow)", value=False)
            gc_fast = st.number_input("Fast SMA Window", min_value=5, max_value=50, value=20)
            gc_slow = st.number_input("Slow SMA Window", min_value=20, max_value=200, value=50)

        with r_col2:
            enable_rsi = st.checkbox("RSI Range Filter", value=True)
            rsi_min = st.slider("Min RSI", min_value=10.0, max_value=60.0, value=40.0)
            rsi_max = st.slider("Max RSI", min_value=40.0, max_value=90.0, value=75.0)

        with r_col3:
            enable_pos_ret = st.checkbox("Positive Return Filter", value=False)
            ret_window = st.number_input(
                "Return Window (Days)", min_value=5, max_value=120, value=20
            )

            enable_max_vol = st.checkbox("Max Annualized Volatility", value=False)
            max_vol_threshold = st.slider(
                "Max Volatility (Annualized %)", min_value=10.0, max_value=100.0, value=40.0
            )

        st.subheader("Explainable Factor Weights (Ranking)")
        w_col1, w_col2, w_col3 = st.columns(3)
        with w_col1:
            w_momentum = st.slider(
                "Momentum Weight (20d Return)", min_value=0.0, max_value=1.0, value=0.6, step=0.1
            )
        with w_col2:
            w_trend = st.slider(
                "Trend Weight (Price / SMA)", min_value=0.0, max_value=1.0, value=0.4, step=0.1
            )
        with w_col3:
            w_vol = st.slider(
                "Volatility Penalty Weight", min_value=0.0, max_value=1.0, value=0.0, step=0.1
            )

        submitted = st.form_submit_button("🚀 Run Point-in-Time Screener", type="primary")

    if submitted:
        if not selected_universe:
            st.error("Please select at least one symbol in the candidate universe.")
            return

        rules = []
        if enable_price_sma:
            rules.append(PriceAboveSmaRule(window=int(sma_window)))
        if enable_golden_cross:
            rules.append(SmaGoldenCrossRule(fast_window=int(gc_fast), slow_window=int(gc_slow)))
        if enable_rsi:
            rules.append(RsiRangeRule(min_rsi=float(rsi_min), max_rsi=float(rsi_max), period=14))
        if enable_pos_ret:
            rules.append(PositiveReturnRule(window=int(ret_window)))
        if enable_max_vol:
            rules.append(MaxVolatilityRule(max_annualized_vol=float(max_vol_threshold / 100.0)))

        # Assemble Ranking Configuration
        weights = {}
        if w_momentum > 0:
            weights["momentum_score"] = w_momentum
        if w_trend > 0:
            weights["trend_score"] = w_trend
        if w_vol > 0:
            weights["volatility_score"] = w_vol

        ranking_cfg = RankingConfiguration(
            weights=weights if weights else {"momentum_score": 1.0},
            higher_is_better={
                "momentum_score": True,
                "trend_score": True,
                "volatility_score": False,
            },
        )

        screener_cfg = ScreenerConfiguration(
            rules=rules,
            combination_mode=comb_mode,
            default_price_basis=price_basis,
            ranking_config=ranking_cfg,
        )

        # Load historical universe data
        start_date = as_of_date - timedelta(days=200)
        with st.spinner("Loading point-in-time market data..."):
            market_data, _ = load_market_data_for_universe(
                symbols=selected_universe,
                start_date=start_date,
                end_date=as_of_date,
                price_basis=price_basis,
            )

        universe_obj = InstrumentUniverse.from_dataframe_dict(market_data, price_basis=price_basis)
        screener = StockScreener(screener_cfg)

        with st.spinner("Evaluating screening criteria and factor ranks..."):
            report = screener.screen_universe(universe=universe_obj, as_of_date=as_of_date)
            st.session_state["screener_report"] = report
            st.session_state["screener_provenance"] = determine_universe_provenance(market_data)

    # Render results if available in session_state
    report = st.session_state.get("screener_report")
    if report is not None:
        st.divider()
        st.subheader("📋 Screening & Ranking Report")
        prov = st.session_state.get("screener_provenance", {})
        render_synthetic_data_badge(
            is_synthetic=prov.get("is_synthetic", True),
            source_label=prov.get("label"),
        )

        m1, m2, m3, m4 = st.columns(4)
        with m1:
            st.metric("As-of Date", str(report.as_of_date))
        with m2:
            st.metric("Total Evaluated", report.total_evaluated)
        with m3:
            st.metric("Eligible Candidates", report.included_count)
        with m4:
            st.metric("Excluded Candidates", report.excluded_count)

        # Eligible Candidates Table
        eligible = report.get_included_candidates()
        if eligible:
            st.markdown("#### 🏆 Ranked Eligible Candidates")
            table_records = []
            for c in eligible:
                row = {
                    "Rank": c.rank,
                    "Symbol": c.symbol,
                    "Composite Score": f"{c.composite_score:.4f}"
                    if c.composite_score is not None
                    else "N/A",
                }
                for f_name, f_val in c.raw_factors.items():
                    row[f_name] = f"{f_val:.4f}" if isinstance(f_val, float) else f_val
                table_records.append(row)

            df_eligible = pd.DataFrame(table_records)
            st.dataframe(df_eligible, use_container_width=True, hide_index=True)

            # Factor contribution bar chart
            if len(eligible) > 1 and any(c.composite_score is not None for c in eligible):
                fig_bar = px.bar(
                    df_eligible,
                    x="Symbol",
                    y="Composite Score",
                    color="Composite Score",
                    color_continuous_scale="Viridis",
                    title="Candidate Factor Composite Ranking",
                )
                st.plotly_chart(fig_bar, use_container_width=True)
        else:
            st.warning("No candidate met all active screening criteria on this evaluation date.")

        # Excluded Candidates Audit
        excluded = report.get_excluded_candidates()
        if excluded:
            with st.expander(f"🚫 Excluded Candidates Audit ({len(excluded)} instruments)"):
                excl_records = [
                    {
                        "Symbol": c.symbol,
                        "Exclusion Reasons": " | ".join(c.exclusion_reasons),
                        "Rule Results": ", ".join(
                            f"{k}: {'PASS' if v.passed else 'FAIL'}"
                            for k, v in c.rule_results.items()
                        ),
                    }
                    for c in excluded
                ]
                st.dataframe(excl_records, use_container_width=True, hide_index=True)
