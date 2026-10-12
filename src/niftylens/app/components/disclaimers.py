"""Standard quantitative compliance, survivorship bias, and data provenance disclaimers."""

import streamlit as st


def render_survivorship_bias_warning() -> None:
    """Render prominent survivorship bias warning banner for backtesting pages."""
    st.warning(
        "⚠️ **Survivorship Bias Disclaimer:** Historical index constituent tracking is "
        "currently unavailable in the local database schema. Backtests operating on a fixed candidate "
        "universe are subject to survivorship bias. Survivorship-bias-free historical backtesting "
        "cannot be claimed until point-in-time index constituent membership tables are integrated.",
        icon="⚠️",
    )


def render_synthetic_data_badge(is_synthetic: bool = True, source_label: str | None = None) -> None:
    """Render data provenance badge distinguishing synthetic fixtures from real market data."""
    if source_label == "MIXED":
        st.error(
            "⚠️ **Data Provenance Alert:** MIXED OBSERVATIONS DETECTED — Synthetic fixtures and real observations "
            "are currently mixed in this dataset. Quantitative results CANNOT be claimed as verified market performance.",
            icon="⚠️",
        )
    elif not is_synthetic:
        st.success(
            f"📊 **Data Provenance:** REAL HISTORICAL MARKET DATA — Historical observations from "
            f"{source_label or 'Yahoo Finance (NSE)'} (Research/Evaluation Use — Not Formally Exchange-Licensed). "
            "Canonical unadjusted bars with point-in-time corporate actions.",
            icon="📊",
        )
    else:
        st.info(
            "🧪 **Data Provenance:** SYNTHETIC FIXTURE RUN — All prices and volume series are algorithmically "
            "generated for software engineering verification and strategy pipeline testing. "
            "They do NOT represent real historical market performance.",
            icon="🧪",
        )


def render_quantitative_disclaimer() -> None:
    """Render general institutional quantitative research disclaimer."""
    st.caption(
        "⚖️ **Research Disclaimer:** NiftyLens is an institutional quantitative research, analytics, "
        "and backtesting framework. It does not place live trades, claim guaranteed returns, "
        "or constitute professional investment advice."
    )


def render_data_trust_badge(
    status: str = "NOT_CHECKED",
    details: str | None = None,
) -> None:
    """Render data trust gate badge distinguishing independently validated data from unverified observations."""
    status_str = (
        status.upper() if isinstance(status, str) else getattr(status, "value", str(status))
    )
    if status_str == "VALIDATED":
        st.success(
            f"🛡️ **Data Trust Gate: VALIDATED** — {details or 'Independently reconciled against authoritative reference dataset within tolerance.'}",
            icon="🛡️",
        )
    elif status_str == "DISCREPANCY":
        st.error(
            f"⚠️ **Data Trust Gate: DISCREPANCY DETECTED** — {details or 'Comparison against authoritative reference detected variances exceeding tolerance. Observations must NOT be treated as verified.'}",
            icon="⚠️",
        )
    elif status_str == "UNRESOLVED":
        st.warning(
            f"❓ **Data Trust Gate: UNRESOLVED** — {details or 'Available reference records do not establish conclusive verification. Research permitted with disclosed uncertainty.'}",
            icon="❓",
        )
    else:
        st.info(
            f"🔍 **Data Trust Gate: NOT_CHECKED** — {details or 'Observations validated for internal mathematical invariants (OHLC bounds, positivity) only. No independent external reference comparison has been executed.'}",
            icon="🔍",
        )


def render_execution_convention_notice(convention_name: str) -> None:
    """Render concise explanation of the chosen order execution timing convention."""
    if convention_name == "NEXT_OPEN":
        st.markdown(
            "⏱️ **Execution Convention — `NEXT_OPEN` (Realistic Standard):** "
            "Signals evaluated at Session $T$ Close execute at Session $T+1$ Open. "
            "Prevents lookahead bias from executing at the same close used to compute the signal."
        )
    elif convention_name == "SAME_CLOSE":
        st.markdown(
            "⏱️ **Execution Convention — `SAME_CLOSE` (Market-on-Close):** "
            "Assumes orders are placed prior to the session cutoff and filled at the final close. "
            "*Caution:* Using the final closing price in the signal before executing at that exact price "
            "represents an idealized liquidity assumption."
        )
