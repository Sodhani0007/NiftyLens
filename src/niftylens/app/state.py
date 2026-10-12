"""Session state and market data services for NiftyLens Streamlit dashboard.

Guarantees:
    - Point-in-time adherence (no lookahead data leaks).
    - Caches market data safely without cross-user leakage.
    - Reuses existing storage repositories and ingestion orchestrator.
"""

from datetime import date, timedelta
from typing import Any

import pandas as pd
import streamlit as st
from sqlalchemy import select

from niftylens.adapters.synthetic import SyntheticAdapter
from niftylens.etl.corporate_actions import CorporateActionAdjuster, CorporateActionEvent
from niftylens.etl.orchestrator import IngestionOrchestrator
from niftylens.storage.database import get_db_session
from niftylens.storage.models import CorporateActionModel, DailyBarModel
from niftylens.storage.repository import (
    CorporateActionRepository,
    DailyBarRepository,
    IngestionAuditRepository,
)

DEFAULT_UNIVERSE = ["RELIANCE", "TCS", "INFY", "HDFCBANK", "ICICIBANK"]
DEMO_UNIVERSE = ["ALPHA_TECH", "BETA_ENG", "GAMMA_POWER", "DELTA_PHARMA"]


def init_session_state() -> None:
    """Initialize Streamlit session state keys if not already present."""
    if "backtest_result" not in st.session_state:
        st.session_state["backtest_result"] = None
    if "screener_report" not in st.session_state:
        st.session_state["screener_report"] = None
    if "is_synthetic_mode" not in st.session_state:
        st.session_state["is_synthetic_mode"] = True
    if "cached_market_data" not in st.session_state:
        st.session_state["cached_market_data"] = {}


def get_database_status() -> dict[str, Any]:
    """Inspect database connection, table row counts, and date freshness."""
    try:
        with get_db_session() as session:
            bar_repo = DailyBarRepository(session)
            total_bars = bar_repo.count_bars()

            # Distinct symbols
            symbols_query = select(DailyBarModel.symbol).distinct()
            db_symbols = sorted([s[0] for s in session.execute(symbols_query).all()])

            # Date range
            min_date, max_date = None, None
            if total_bars > 0:
                from sqlalchemy import func

                min_date = session.execute(func.min(DailyBarModel.trade_date)).scalar()
                max_date = session.execute(func.max(DailyBarModel.trade_date)).scalar()

            # Audits
            audit_repo = IngestionAuditRepository(session)
            recent_audits = audit_repo.list_audits(limit=5)

            # Corporate Actions count
            ca_count = session.execute(
                select(CorporateActionModel).count()
                if hasattr(select(CorporateActionModel), "count")
                else select(func.count(CorporateActionModel.event_id))
            ).scalar()

            # Real vs Synthetic counts & symbols
            from sqlalchemy import func

            real_bars = (
                session.execute(
                    select(func.count(DailyBarModel.id)).where(
                        DailyBarModel.source == "YAHOO_FINANCE"
                    )
                ).scalar()
                or 0
            )
            synthetic_bars = (
                session.execute(
                    select(func.count(DailyBarModel.id)).where(
                        DailyBarModel.source != "YAHOO_FINANCE"
                    )
                ).scalar()
                or 0
            )

            real_symbols = sorted(
                [
                    s[0]
                    for s in session.execute(
                        select(DailyBarModel.symbol)
                        .distinct()
                        .where(DailyBarModel.source == "YAHOO_FINANCE")
                    ).all()
                ]
            )
            synthetic_symbols = sorted(
                [
                    s[0]
                    for s in session.execute(
                        select(DailyBarModel.symbol)
                        .distinct()
                        .where(DailyBarModel.source != "YAHOO_FINANCE")
                    ).all()
                ]
            )

            return {
                "connected": True,
                "total_bars": total_bars,
                "real_bars": real_bars,
                "synthetic_bars": synthetic_bars,
                "symbols": db_symbols,
                "real_symbols": real_symbols,
                "synthetic_symbols": synthetic_symbols,
                "min_date": min_date,
                "max_date": max_date,
                "corporate_actions_count": ca_count,
                "recent_audits": recent_audits,
                "error": None,
            }
    except Exception as exc:
        return {
            "connected": False,
            "total_bars": 0,
            "real_bars": 0,
            "synthetic_bars": 0,
            "symbols": [],
            "real_symbols": [],
            "synthetic_symbols": [],
            "min_date": None,
            "max_date": None,
            "corporate_actions_count": 0,
            "recent_audits": [],
            "error": str(exc),
        }


def get_available_symbols() -> list[str]:
    """Return all available symbols in the database, or default universe if empty."""
    db_stat = get_database_status()
    if db_stat["connected"] and db_stat["symbols"]:
        return db_stat["symbols"]
    return sorted(set(DEFAULT_UNIVERSE + DEMO_UNIVERSE))


def load_symbol_bars_from_db(
    symbol: str,
    start_date: date | None = None,
    end_date: date | None = None,
) -> pd.DataFrame:
    """Load historical daily bars for a single symbol from the database."""
    try:
        with get_db_session() as session:
            repo = DailyBarRepository(session)
            df = repo.get_bars(symbol=symbol, start_date=start_date, end_date=end_date)
            return df
    except Exception:
        return pd.DataFrame()


def load_corporate_actions_from_db(
    symbol: str,
    as_of_date: date | None = None,
) -> list[CorporateActionEvent]:
    """Retrieve persisted corporate actions from database converted to domain objects."""
    try:
        with get_db_session() as session:
            repo = CorporateActionRepository(session)
            models = repo.get_actions(symbol=symbol, as_of_date=as_of_date)
            domain_events = []
            for m in models:
                domain_events.append(
                    CorporateActionEvent(
                        symbol=m.symbol,
                        ex_date=m.ex_date,
                        action_type=m.action_type,
                        event_id=m.event_id,
                        announcement_date=m.announcement_date,
                        record_date=m.record_date,
                        payment_date=m.payment_date,
                        ratio_numerator=m.ratio_numerator,
                        ratio_denominator=m.ratio_denominator,
                        dividend_amount=m.dividend_amount,
                        currency=m.currency,
                        source=m.source,
                        is_synthetic=m.is_synthetic,
                        is_valid=m.is_valid,
                        notes=m.notes,
                    )
                )
            return domain_events
    except Exception:
        return []


def generate_synthetic_bars_for_symbol(
    symbol: str,
    start_date: date,
    end_date: date,
) -> pd.DataFrame:
    """Generate on-the-fly synthetic daily bars using SyntheticAdapter."""
    adapter = SyntheticAdapter()
    res = adapter.fetch_daily_bars(symbol=symbol, start_date=start_date, end_date=end_date)
    return res.data


def load_market_data_for_universe(
    symbols: list[str],
    start_date: date,
    end_date: date,
    price_basis: str = "close",
    fallback_to_synthetic: bool = True,
) -> tuple[dict[str, pd.DataFrame], dict[str, list[CorporateActionEvent]]]:
    """Load canonical market data and corporate actions for an entire symbol universe.

    Guarantees:
        - If DB has data, loads from DB.
        - If DB lacks data and fallback_to_synthetic is True, generates synthetic fixtures.
        - Computes adjusted series ('adj_close', etc.) via CorporateActionAdjuster.
        - Sorts all dataframes chronologically.
    """
    market_data: dict[str, pd.DataFrame] = {}
    corporate_actions: dict[str, list[CorporateActionEvent]] = {}
    adjuster = CorporateActionAdjuster()

    for sym in symbols:
        df = load_symbol_bars_from_db(sym, start_date, end_date)
        cas = load_corporate_actions_from_db(sym, as_of_date=end_date)

        if df.empty and fallback_to_synthetic:
            df = generate_synthetic_bars_for_symbol(sym, start_date, end_date)

        if not df.empty:
            df = df.sort_values("trade_date").reset_index(drop=True)
            # Filter corporate actions to only those applicable to this historical window
            min_date = df["trade_date"].min()
            applicable_cas = [c for c in cas if c.ex_date > min_date]

            # Ensure open, high, low, close, volume exist
            if "adj_close" not in df.columns:
                if applicable_cas:
                    adj_df = adjuster.derive_adjusted_series(
                        df, applicable_cas, as_of_date=end_date
                    )
                    df["adj_close"] = adj_df["adj_close"]
                    df["adj_open"] = adj_df["adj_open"]
                    df["adj_high"] = adj_df["adj_high"]
                    df["adj_low"] = adj_df["adj_low"]
                    df["adj_volume"] = adj_df["adj_volume"]
                else:
                    df["adj_close"] = df["close"]
                    df["adj_open"] = df["open"]
                    df["adj_high"] = df["high"]
                    df["adj_low"] = df["low"]
                    df["adj_volume"] = df["volume"]

            market_data[sym] = df
            corporate_actions[sym] = applicable_cas

    return market_data, corporate_actions


def seed_synthetic_research_universe(n_days: int = 100) -> int:
    """Idempotently ingest synthetic research universe into SQLite database via IngestionOrchestrator."""
    orchestrator = IngestionOrchestrator()
    end_date = date.today()
    # Approx n_days business days
    start_date = end_date - timedelta(days=int(n_days * 1.5))

    symbols_to_seed = ["RELIANCE", "TCS", "INFY", "HDFCBANK", "ICICIBANK"]
    total_ingested = 0

    for sym in symbols_to_seed:
        result = orchestrator.ingest_historical_range(
            symbol=sym,
            start_date=start_date,
            end_date=end_date,
        )
        total_ingested += result.accepted_records_count

    return total_ingested


def determine_universe_provenance(market_data: dict[str, pd.DataFrame]) -> dict[str, Any]:
    """Examine loaded universe dataframes to determine pure real, pure synthetic, or mixed provenance."""
    if not market_data:
        return {
            "status": "EMPTY",
            "is_synthetic": True,
            "sources": [],
            "label": "No Data Available",
        }

    sources = set()
    for _sym, df in market_data.items():
        if not df.empty and "source" in df.columns:
            sources.update(df["source"].dropna().unique())
        else:
            sources.add("SYNTHETIC")

    is_all_real = len(sources) == 1 and "YAHOO_FINANCE" in sources
    is_all_synthetic = len(sources) == 1 and ("SYNTHETIC" in sources or "FIXTURE" in sources)

    if is_all_real:
        return {
            "status": "REAL",
            "is_synthetic": False,
            "sources": list(sources),
            "label": "REAL HISTORICAL MARKET DATA (Yahoo Finance / NSE)",
        }
    elif is_all_synthetic:
        return {
            "status": "SYNTHETIC",
            "is_synthetic": True,
            "sources": list(sources),
            "label": "SYNTHETIC FIXTURE RUN",
        }
    else:
        return {
            "status": "MIXED",
            "is_synthetic": True,  # Treat mixed as synthetic for safety
            "sources": list(sources),
            "label": "MIXED DATA WARNING (Real and Synthetic observations present)",
        }


def ingest_real_market_data(
    symbols: list[str],
    start_date: date,
    end_date: date,
) -> dict[str, Any]:
    """Ingest real market data from Yahoo Finance (NSE) using IngestionOrchestrator."""
    from niftylens.adapters.yahoo import YahooFinanceAdapter

    adapter = YahooFinanceAdapter()
    orchestrator = IngestionOrchestrator(adapter=adapter)
    results = []
    total_persisted = 0
    total_ca = 0

    for sym in symbols:
        clean_sym = sym.strip().upper()
        if not clean_sym:
            continue
        res = orchestrator.ingest_historical_range(
            symbol=clean_sym,
            start_date=start_date,
            end_date=end_date,
        )
        results.append(res)
        total_persisted += res.accepted_records_count
        if res.metadata and "corporate_actions" in res.metadata:
            total_ca += len(res.metadata["corporate_actions"])

    return {
        "results": results,
        "total_persisted": total_persisted,
        "total_corporate_actions": total_ca,
    }
