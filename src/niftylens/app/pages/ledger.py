"""Page 6: Trade & Portfolio Ledger — Fills, Holdings, Corporate Actions, and CSV Exports."""

import pandas as pd
import streamlit as st

from niftylens.app.components.disclaimers import render_synthetic_data_badge
from niftylens.backtesting.reporting import BacktestResult


def render_ledger_page() -> None:
    """Render granular audit trail of trade fills, cash snapshots, corporate actions, and export buttons."""
    st.title("📖 Trade & Portfolio Ledger")
    st.caption(
        "Complete trade execution history, session cash reconciliation, and corporate action audit trails."
    )

    res: BacktestResult | None = st.session_state.get("backtest_result")
    if res is None:
        st.info(
            "ℹ️ No backtest record available. Please launch a strategy simulation in the 'Backtesting Lab' first."
        )
        return

    render_synthetic_data_badge(
        is_synthetic=res.config.is_synthetic,
        source_label=res.provenance.get("data_source_disclaimer"),
    )

    # Export Section
    st.subheader("📥 Export Backtest Research Artifacts")
    e_col1, e_col2, e_col3 = st.columns(3)

    fills_df = res.trades_table
    equity_df = res.equity_curve
    metrics_dict = res.metrics.to_dict()
    metrics_df = pd.DataFrame(list(metrics_dict.items()), columns=["Metric", "Value"])

    with e_col1:
        st.download_button(
            label="💾 Download Trade Fills CSV",
            data=fills_df.to_csv(index=False),
            file_name=f"{res.strategy_name.lower().replace(' ', '_')}_fills.csv",
            mime="text/csv",
        )
    with e_col2:
        st.download_button(
            label="💾 Download Equity Snapshots CSV",
            data=equity_df.to_csv(index=False),
            file_name=f"{res.strategy_name.lower().replace(' ', '_')}_snapshots.csv",
            mime="text/csv",
        )
    with e_col3:
        st.download_button(
            label="💾 Download Metrics Summary CSV",
            data=metrics_df.to_csv(index=False),
            file_name=f"{res.strategy_name.lower().replace(' ', '_')}_metrics.csv",
            mime="text/csv",
        )

    st.divider()

    # Section 1: Trade Fills Ledger
    st.subheader(f"📑 Executed Trade Orders ({len(res.portfolio.fills)} fills)")
    if not fills_df.empty:
        # Filter controls
        f_col1, f_col2 = st.columns(2)
        with f_col1:
            sym_filter = st.multiselect(
                "Filter by Symbol", options=sorted(fills_df["symbol"].unique()), default=[]
            )
        with f_col2:
            side_filter = st.multiselect("Filter by Side", options=["BUY", "SELL"], default=[])

        filtered_fills = fills_df.copy()
        if sym_filter:
            filtered_fills = filtered_fills[filtered_fills["symbol"].isin(sym_filter)]
        if side_filter:
            filtered_fills = filtered_fills[filtered_fills["side"].isin(side_filter)]

        st.dataframe(filtered_fills, use_container_width=True, hide_index=True)
    else:
        st.caption("No trade fills were generated during this backtest simulation.")

    st.divider()

    # Section 2: Session Equity & Cash History
    st.subheader("🏦 Session Cash & Marked-to-Market Holdings History")
    st.dataframe(equity_df, use_container_width=True, hide_index=True)

    st.divider()

    # Section 3: Corporate Action Audit Trail
    st.subheader("📌 Applied Corporate Actions Log")
    ca_log = res.portfolio.corporate_action_log
    if ca_log:
        df_ca = pd.DataFrame(ca_log)
        st.dataframe(df_ca, use_container_width=True, hide_index=True)
    else:
        st.caption(
            "No corporate actions affected active overnight portfolio holdings during this simulation window."
        )

    # Section 4: Current Positions Status
    st.subheader("📦 Final Portfolio Position Status")
    pos_records = []
    for sym, pos in res.portfolio.positions.items():
        if pos.quantity > 0:
            pos_records.append(
                {
                    "Symbol": sym,
                    "Shares Held": pos.quantity,
                    "Average Cost (₹)": round(pos.avg_cost, 2),
                    "Realized P&L (₹)": round(pos.realized_pnl, 2),
                    "Trades Count": pos.trades_count,
                }
            )
    if pos_records:
        st.dataframe(pos_records, use_container_width=True, hide_index=True)
    else:
        st.caption("Portfolio is 100% in cash at the end of the simulation.")
