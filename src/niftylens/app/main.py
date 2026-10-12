"""NiftyLens — Quantitative Research & Market Intelligence Dashboard.

Phase 7 Streamlit Application Entrypoint.
"""

import streamlit as st

from niftylens.app.pages.backtest_lab import render_backtest_lab_page
from niftylens.app.pages.ledger import render_ledger_page
from niftylens.app.pages.market_explorer import render_market_explorer_page
from niftylens.app.pages.overview import render_overview_page
from niftylens.app.pages.performance import render_performance_page
from niftylens.app.pages.screener import render_screener_page
from niftylens.app.state import init_session_state


def main() -> None:
    """Main application layout, global theme configuration, and page router."""
    st.set_page_config(
        page_title="NiftyLens — Indian Equity Intelligence",
        page_icon="📈",
        layout="wide",
        initial_sidebar_state="expanded",
    )

    # Global custom terminal styling
    st.markdown(
        """
        <style>
        .main-header {
            font-size: 1.6rem;
            font-weight: 700;
            color: #1e3a8a;
            margin-bottom: 0.2rem;
        }
        .sub-header {
            font-size: 0.95rem;
            color: #64748b;
            margin-bottom: 1.2rem;
        }
        .status-badge-ok {
            background-color: #ecfdf5;
            color: #065f46;
            padding: 0.2rem 0.5rem;
            border-radius: 4px;
            font-size: 0.8rem;
            font-weight: 600;
        }
        .status-badge-warn {
            background-color: #fffbeb;
            color: #92400e;
            padding: 0.2rem 0.5rem;
            border-radius: 4px;
            font-size: 0.8rem;
            font-weight: 600;
        }
        </style>
        """,
        unsafe_allow_html=True,
    )

    init_session_state()

    # Sidebar Navigation
    with st.sidebar:
        st.markdown("## 🇮🇳 **NiftyLens**")
        st.caption("Indian Equity Research & Backtesting Engine")

        page_choice = st.radio(
            "Research Modules",
            options=[
                "Overview",
                "Market Explorer",
                "Stock Screener",
                "Backtesting Lab",
                "Performance Analysis",
                "Trade & Portfolio Ledger",
            ],
            index=0,
        )

        st.divider()
        st.markdown("#### System Environment")
        st.caption("• **Runtime:** Python 3.14.2 (Target 3.12+)")
        st.caption("• **Engine:** Event-Driven `NEXT_OPEN`")
        st.caption("• **Storage:** SQLite (Verified)")
        st.caption("• **PostgreSQL:** Unverified")
        st.caption("• **Data Provider:** SYNTHETIC")

        st.divider()
        st.caption("NiftyLens Phase 7 Research Interface v0.1.0")

    # Route to selected page
    if page_choice == "Overview":
        render_overview_page()
    elif page_choice == "Market Explorer":
        render_market_explorer_page()
    elif page_choice == "Stock Screener":
        render_screener_page()
    elif page_choice == "Backtesting Lab":
        render_backtest_lab_page()
    elif page_choice == "Performance Analysis":
        render_performance_page()
    elif page_choice == "Trade & Portfolio Ledger":
        render_ledger_page()


if __name__ == "__main__":
    main()
