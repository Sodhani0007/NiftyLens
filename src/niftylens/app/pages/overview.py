"""Page 1: Platform Overview & Market Data Status."""

import streamlit as st

from niftylens.app.components.disclaimers import (
    render_quantitative_disclaimer,
    render_synthetic_data_badge,
)
from niftylens.app.state import get_database_status, seed_synthetic_research_universe


def render_overview_page() -> None:
    """Render Platform Overview, Data Source Status, and Market Breadth."""
    st.title("🏛️ NiftyLens — Quantitative Research Platform")
    st.markdown(
        "Welcome to **NiftyLens**, an institutional research and market intelligence platform "
        "designed for Indian equities. NiftyLens provides event-driven backtesting, corporate-action "
        "reconciliation, point-in-time stock screening, and quantitative risk analytics."
    )

    render_quantitative_disclaimer()
    st.divider()

    # Section 1: System & Data Source Status
    st.subheader("📡 Data Environment & Provider Status")
    db_status = get_database_status()

    col1, col2, col3, col4 = st.columns(4)
    with col1:
        st.metric(
            "Storage Backend",
            "SQLite (Local Dev)",
            help="PostgreSQL ready with verified DDL/upsert",
        )
    with col2:
        status_label = "Online" if db_status["connected"] else "Offline"
        st.metric("Database Status", status_label, help="SQLAlchemy connection pool status")
    with col3:
        st.metric(
            "Real Provider",
            "YAHOO_FINANCE",
            help="Historical daily OHLCV & Corporate Actions (NSE)",
        )
    with col4:
        st.metric(
            "External Scraping",
            "DISABLED",
            help="No unauthorized website scrapers; uses Yahoo Finance v8 chart interface (research/evaluation only)",
        )

    has_real_data = db_status.get("real_bars", 0) > 0
    has_synthetic_data = db_status.get("synthetic_bars", 0) > 0

    if has_real_data and not has_synthetic_data:
        render_synthetic_data_badge(is_synthetic=False, source_label="Yahoo Finance (NSE)")
    elif has_real_data and has_synthetic_data:
        st.warning(
            f"ℹ️ **Database Status:** Contains BOTH Real Market Data ({db_status['real_bars']} bars) "
            f"and Synthetic Fixtures ({db_status['synthetic_bars']} bars). Segregated below.",
            icon="ℹ️",
        )
    else:
        render_synthetic_data_badge(is_synthetic=True)

    # Section 2: Persisted Data Coverage & Freshness
    st.subheader("💾 Database Coverage & Data Freshness")

    if db_status["connected"]:
        c1, c2, c3, c4 = st.columns(4)
        with c1:
            st.metric("Total Daily Bars", f"{db_status['total_bars']:,}")
        with c2:
            st.metric("Real Market Bars", f"{db_status.get('real_bars', 0):,}")
        with c3:
            st.metric("Synthetic Bars", f"{db_status.get('synthetic_bars', 0):,}")
        with c4:
            st.metric("Corporate Actions", f"{db_status['corporate_actions_count']:,}")

        rcol1, rcol2 = st.columns(2)
        with rcol1:
            if db_status.get("real_symbols"):
                st.markdown(
                    f"🟢 **Real Market Symbols (NSE):** `{', '.join(db_status['real_symbols'])}`"
                )
            else:
                st.markdown("🟢 **Real Market Symbols (NSE):** *None ingested yet*")
        with rcol2:
            if db_status.get("synthetic_symbols"):
                st.markdown(
                    f"🧪 **Synthetic Fixture Symbols:** `{', '.join(db_status['synthetic_symbols'])}`"
                )
            else:
                st.markdown("🧪 **Synthetic Fixture Symbols:** *None in DB*")

        if db_status["min_date"] and db_status["max_date"]:
            st.caption(f"📅 Database Date Span: {db_status['min_date']} to {db_status['max_date']}")

        # Ingestion Controls
        st.markdown("---")
        st.subheader("📥 Ingestion Operations & Data Pipeline")

        tab_real, tab_synth = st.tabs(
            ["📊 Ingest Real Market Data (NSE / Yahoo Finance)", "🧪 Seed Synthetic Universe"]
        )

        with tab_real:
            st.markdown(
                "Ingest historical daily OHLCV and corporate actions for Indian equities via `YahooFinanceAdapter` "
                "(for research/evaluation). Data is validated for OHLC invariants, hashed with SHA-256 for snapshot "
                "auditability, and idempotently upserted to the database."
            )
            ing_col1, ing_col2, ing_col3 = st.columns([2, 1.5, 1.5])
            with ing_col1:
                real_syms_input = st.text_input(
                    "NSE Equity Symbols (comma-separated)",
                    value="TCS, RELIANCE, INFY",
                    help="Symbols listed on National Stock Exchange of India (e.g. TCS, RELIANCE, INFY, ^NSEI)",
                )
            from datetime import date

            today = date.today()
            with ing_col2:
                real_start = st.date_input("Start Date", value=date(2024, 1, 1), max_value=today)
            with ing_col3:
                real_end = st.date_input("End Date", value=date(2024, 2, 15), max_value=today)

            if st.button("📥 Fetch & Ingest Real Data (NSE)", type="primary"):
                symbols_to_fetch = [
                    s.strip().upper() for s in real_syms_input.split(",") if s.strip()
                ]
                if not symbols_to_fetch:
                    st.error("Please enter at least one valid symbol.")
                elif real_start >= real_end:
                    st.error("Start date must be strictly before end date.")
                else:
                    with st.spinner(f"Ingesting real historical data for {symbols_to_fetch}..."):
                        from niftylens.app.state import ingest_real_market_data

                        res = ingest_real_market_data(symbols_to_fetch, real_start, real_end)
                        st.success(
                            f"✅ Successfully ingested {res['total_persisted']} records across "
                            f"{len(symbols_to_fetch)} symbols. Corporate actions detected: {res['total_corporate_actions']}!"
                        )
                        st.rerun()

        with tab_synth:
            st.markdown(
                "Ingest a 100-session synthetic research universe (`RELIANCE`, `TCS`, `INFY`, `HDFCBANK`, `ICICIBANK`) "
                "into the database using the Phase 2 `IngestionOrchestrator` with cryptographic snapshot audits."
            )
            if st.button("🚀 Ingest Synthetic Universe to Database"):
                with st.spinner("Executing IngestionOrchestrator..."):
                    count = seed_synthetic_research_universe(n_days=100)
                    st.success(f"Successfully ingested {count} daily bars with SHA-256 audit logs!")
                    st.rerun()

        # Recent Ingestion Audits Table
        if db_status["recent_audits"]:
            st.markdown("##### 📜 Recent Ingestion Audits & Provenance Trails")
            audit_data = [
                {
                    "Run ID": a.run_id[:8],
                    "Symbol": a.symbol,
                    "Provider": a.provider,
                    "Date Range": f"{a.start_date} to {a.end_date}",
                    "Status": a.status,
                    "Persisted": a.persisted_count,
                    "Type": "REAL MARKET DATA" if a.provider == "YAHOO_FINANCE" else "SYNTHETIC",
                    "Checksum (SHA-256)": (
                        a.snapshot_checksum[:12] + "..." if a.snapshot_checksum else "N/A"
                    ),
                }
                for a in db_status["recent_audits"]
            ]
            st.dataframe(audit_data, use_container_width=True, hide_index=True)

    else:
        st.error(f"Failed to connect to database: {db_status['error']}")

    # Section 3: Architecture & Phase Capabilities
    st.divider()
    st.subheader("🧭 Core Platform Modules & Navigation")
    m1, m2, m3 = st.columns(3)
    with m1:
        st.markdown("#### 📈 Market Explorer")
        st.caption(
            "Interactive Candlestick & Volume charts, adjusted vs unadjusted price series, and technical indicator overlays."
        )
    with m2:
        st.markdown("#### 🔍 Stock Screener")
        st.caption(
            "Point-in-time factor screening, boolean AND/OR rules, and explainable multi-factor composite ranking."
        )
    with m3:
        st.markdown("#### 🧪 Backtesting Lab & Tear Sheets")
        st.caption(
            "Event-driven NEXT_OPEN simulation, Indian delivery friction models, cash reconciliation, and trade ledgers."
        )
