# NiftyLens

**Indian Equity Market Intelligence & Quantitative Research Platform**

NiftyLens is a modular Python research platform designed for quantitative research, data engineering, and market intelligence on Indian equities (NSE/BSE).

---

## 1. Project Purpose & Scope

The objective of NiftyLens is to provide an institutional-grade, reproducible pipeline that:
- Ingests permitted historical Indian market data without unauthorized web scraping.
- Archives raw, unmodified snapshots with cryptographic SHA-256 checksums before transformation.
- Enforces strict data contracts and validation rules on OHLCV prices and volumes.
- Persists canonical daily bars idempotently using relational constraints (`symbol`, `trade_date`).
- Maintains an immutable audit trail of every ingestion cycle.
- Evaluates quantitative strategies with point-in-time constraints and realistic Indian transaction costs.

> [!CAUTION]
> **Safety & Research Disclaimer:**
> NiftyLens is strictly an analytics and quantitative research platform. It does not place live market orders and does not guarantee investment returns.
> 
> **Notice on Current Data:** All market observations generated in this milestone are **100% synthetic algorithmic fixtures**. They are designed exclusively for pipeline validation and must never be treated as real NSE/BSE market prices.

---

## 2. Current Implementation Status

### Milestone 1: Engineering Skeleton & Data Contracts (Completed)
- Python 3.12 package structure (`src/niftylens`).
- Configuration management with `pydantic-settings`.
- Structured logging with automatic secret redaction.
- Base adapter interface and canonical daily bar validation schemas.

### Milestone 2: Ingestion Orchestration & Raw Snapshots (Completed)
- **Raw Snapshot Store (`src/niftylens/storage/snapshot.py`):** JSON snapshot archival with SHA-256 checksums and secret sanitization.
- **Ingestion Orchestrator (`src/niftylens/etl/orchestrator.py`):** Multi-stage ingestion coordinating adapter retrieval, raw archival, validation, and persistence.
- **Database Persistence (`src/niftylens/storage/models.py`, `repository.py`):** SQLAlchemy ORM models for `daily_bars` and `ingestion_audit`.
- **Alembic Migrations (`alembic/`):** Full migration script `001_initial_schema` with upgrade and downgrade tests.
### Milestone 3: Corporate Actions Adjustment & Point-in-Time Engine (Completed)
- **Corporate Action Domain Events (`src/niftylens/etl/corporate_actions.py`):** Immutable dataclass `CorporateActionEvent` supporting `STOCK_SPLIT`, `BONUS_ISSUE`, and `CASH_DIVIDEND` with strict parameter validation and auto-generated deterministic `event_id`.
- **Adjustment Service (`CorporateActionAdjuster`):** Backward-adjustment engine calculating continuous historical price and volume series without mutating raw inputs.
- **Point-in-Time Reproducibility:** Supports `as_of_date` filtering to exclude any event effective after the evaluation date, strictly preventing lookahead bias.
- **Relational Persistence (`src/niftylens/storage/models.py`, `repository.py`):** `CorporateActionModel` and `CorporateActionRepository` for persisting and querying corporate action announcements.
- **Alembic Migrations:** Migration `002_corporate_actions_schema` adding `corporate_actions` table with composite index `(symbol, ex_date)` and SQLite/PostgreSQL compatibility.

---

## 3. Data Ingestion Architecture & Provenance

```
[ Synthetic Adapter ] ──► [ Raw Snapshot Store ] ──► [ Normalizer & Validator ]
                                 │                               │
                      SHA-256 Verified JSON               Accepted Bars
                                 │                               │
                                 ▼                               ▼
                      [ data/raw/*.json ]             [ daily_bars Table ]
                                                                 │
                                                      Audit Log Entry
                                                                 │
                                                                 ▼
                                                    [ ingestion_audit Table ]

[ Corporate Actions ] ──► [ corporate_actions Table ]
                                 │
                                 ▼
                     [ CorporateActionAdjuster ] (Point-in-Time as_of_date)
                                 │
                                 ▼
                 [ Adjusted OHLCV Price Series ]
```

### Snapshot Structure
Snapshots are archived under `data/raw/` in JSON format with deterministic key ordering:
```json
{
  "schema_version": "1.0",
  "snapshot_id": "8c4f2e91a0bd",
  "provider": "SYNTHETIC",
  "symbol": "TCS",
  "start_date": "2024-01-01",
  "end_date": "2024-01-31",
  "retrieved_at": "2026-10-12T02:00:00Z",
  "record_count": 23,
  "is_synthetic": true,
  "records": [ ... ]
}
```

### Audit Status Model
Each ingestion run records an immutable entry in `ingestion_audit`:
- `SUCCESS`: All fetched observations passed contract validation and were persisted.
- `PARTIAL`: Corrupt records were rejected and logged; valid observations were persisted.
- `FAILED`: Ingestion cycle aborted (adapter error, validation failure, or database error).
- `EMPTY`: No market observations (e.g., weekend or official exchange holiday).

---

## 4. Setup & Local Usage

### Environment Setup
```bash
# Clone and navigate to repository
cd niftylens

# Create virtual environment
python -m venv .venv
.venv\Scripts\activate      # Windows
# source .venv/bin/activate # Linux/macOS

# Install in editable mode with development dependencies
pip install -e .[dev]

# Run database migrations
alembic upgrade head
```

### Running an Ingestion Cycle Locally
```python
from datetime import date
from niftylens.etl.orchestrator import IngestionOrchestrator

orchestrator = IngestionOrchestrator()

report = orchestrator.ingest(
    symbol="RELIANCE",
    start_date=date(2024, 1, 1),
    end_date=date(2024, 1, 31),
)

print(f"Run ID: {report.run_id}")
print(f"Status: {report.status}")
print(f"Fetched: {report.fetched_count}, Persisted: {report.persisted_count}")
print(f"Snapshot File: {report.snapshot_path}")
print(f"SHA-256: {report.snapshot_checksum}")
```

### Inspecting Ingested Data and Audit Logs
```python
from niftylens.storage.database import create_db_engine, get_session_factory
from niftylens.storage.repository import DailyBarRepository, IngestionAuditRepository

engine = create_db_engine()
session_factory = get_session_factory(engine)

with session_factory() as session:
    bar_repo = DailyBarRepository(session)
    audit_repo = IngestionAuditRepository(session)

    # Inspect historical bars
    df = bar_repo.get_bars("RELIANCE")
    print(df.tail())

    # Inspect recent audit logs
    audits = audit_repo.list_audits("RELIANCE", limit=5)
    for a in audits:
        print(f"Run {a.run_id}: {a.status} ({a.persisted_count} rows persisted)")
```

### Calculating Point-in-Time Adjusted Prices (Phase 3)
```python
from datetime import date
from niftylens.common.types import CorporateActionType
from niftylens.etl.corporate_actions import CorporateActionAdjuster, CorporateActionEvent
from niftylens.storage.database import create_db_engine, get_session_factory
from niftylens.storage.repository import CorporateActionRepository, DailyBarRepository

engine = create_db_engine()
session_factory = get_session_factory(engine)

# 1. Define and persist corporate actions
with session_factory() as session:
    corp_repo = CorporateActionRepository(session)
    split_event = CorporateActionEvent(
        symbol="TCS",
        ex_date=date(2024, 1, 15),
        action_type=CorporateActionType.STOCK_SPLIT,
        ratio_numerator=2.0,
        ratio_denominator=1.0,
        notes="2:1 Stock Split",
    )
    corp_repo.upsert_action(split_event)
    session.commit()

# 2. Derive point-in-time adjusted price series
with session_factory() as session:
    bar_repo = DailyBarRepository(session)
    corp_repo = CorporateActionRepository(session)

    raw_bars = bar_repo.get_bars("TCS")
    actions = corp_repo.get_actions("TCS", as_of_date=date(2024, 1, 20))

    adjuster = CorporateActionAdjuster()
    adjusted_df = adjuster.derive_adjusted_series(raw_bars, actions, as_of_date=date(2024, 1, 20))

    print(
        adjusted_df[["trade_date", "close", "adj_close", "split_factor", "dividend_factor"]].tail()
    )
```

### Launching the Streamlit Research Dashboard (Phase 7)
The interactive multi-page quantitative research dashboard can be launched locally with:
```bash
streamlit run src/niftylens/app/main.py
```

The application provides six research modules:
1. **Overview:** System health, database connection, symbol universe, data freshness, and raw audit log viewer.
2. **Market Explorer:** Interactive Plotly candlestick/volume charts, selectable unadjusted vs adjusted views, technical indicator overlays (SMA, EMA, Bollinger Bands, RSI, MACD), and corporate action markers.
3. **Stock Screener:** Phase 5 `StockScreener` integration with configurable filter rules, `AND`/`OR` combination logic, explainable factor weights, transparent score decomposition, and auditable exclusion reasons.
4. **Backtesting Lab:** Event-driven simulation parameterized by strategy, universe, date range, rebalance cadence, cash reserve, execution timing (`NEXT_OPEN` vs `SAME_CLOSE`), and Indian delivery transaction costs.
5. **Performance Analysis:** Comprehensive tear-sheet featuring equity curves against benchmarks, underwater drawdowns, monthly return tables, and risk metrics with safe `N/A` handling.
6. **Trade & Portfolio Ledger:** Chronological trade fills, daily cash and equity snapshots, corporate action events, and one-click CSV research data exports.

---

## 5. Verification & Testing

Run the full test suite with coverage:
```bash
pytest
```
Run Ruff linting and formatting verification:
```bash
ruff check .
ruff format --check .
```
Verify Alembic schema alignment:
```bash
alembic check
```
Run Phase 4 financial analytics engine smoke test:
```bash
python scripts/smoke_phase4.py
```
Run Phase 5 stock screening and ranking demonstration:
```bash
python scripts/demo_screening.py
```

---

## 6. Milestone Progress

1. **Phase 1:** Engineering Skeleton & Data Contracts *(Completed & Verified)*
2. **Phase 2:** Reproducible Ingestion, Raw Snapshots & Audit Trail *(Completed & Hardened)*
3. **Phase 3:** Corporate Actions Adjustment & Point-in-Time Engine *(Completed & Hardened)*
4. **Phase 4:** Financial Analytics Engine: Returns, Indicators & Benchmark Metrics *(Completed & Verified)*
5. **Phase 5:** Stock Screening, Explainable Ranking & Universe Management *(Completed & Verified)*
6. **Phase 6:** Historical Backtesting Engine, Indian Transaction Costs & Portfolio Accounting *(Completed & Audited)*
7. **Phase 7:** Streamlit Multi-Page Research Dashboard *(Completed & Verified)*
8. **Phase 8:** Verified Real-Data Integration, Production Compatibility & Release Hardening *(Completed & Verified)*

---

## 7. Phase 8 Real-Data Integration & Production Compatibility

### 7.1 Verified Market Data Adapter (`YahooFinanceAdapter`)
- **Provider:** Yahoo Finance Chart API v8 (`https://query1.finance.yahoo.com/v8/finance/chart/{ticker}`).
- **Coverage:** Indian equities traded on the National Stock Exchange (`.NS` ticker suffix, e.g., `TCS.NS`, `RELIANCE.NS`, `INFY.NS`) and the Nifty 50 benchmark (`^NSEI`).
- **Features:** Real historical daily OHLCV in INR, trading timestamps in IST, cash dividend amounts and ex-dates, and stock split ratios.
- **Data Integrity:** Strict OHLC invariants ($H \ge \max(O, C)$, $L \le \min(O, C)$, $V \ge 0$), duplicate rejection, chronological sorting, and cryptographic SHA-256 raw snapshot archival.

### 7.2 Historical Data Integrity & Reconciliation
- **`HistoricalDataReconciler` (`src/niftylens/etl/reconciliation.py`):** Cross-compares downloaded provider observations against authoritative reference datasets (e.g. exchange bhavcopy archives) within configurable percentage tolerances.
- **Bar Invariant Checking:** Flags non-positive prices, violated bounding conditions, negative volume, and chronological anomalies.

### 7.3 Survivorship Bias & Point-in-Time Universe Management
- **`PointInTimeUniverseManager` (`src/niftylens/screening/constituents.py`):** Effective-dated index constituent tenure tracking (`effective_from`, `effective_to`).
- **Methodological Discipline:** Distinguishes fixed modern baskets from historically reconstituted point-in-time index memberships.

### 7.4 Database Dialects & Environment Status
- **PostgreSQL:** DDL compilation, PostgreSQL schema generation, and `ON CONFLICT (symbol, trade_date) DO UPDATE` upsert verified in `tests/integration/test_postgres_compatibility.py`. Live connection is gated by `TEST_POSTGRES_URL`.
- **Python 3.12 / 3.14 Compatibility:** All code adheres strictly to PEP 585 / PEP 604 standard typing and passes clean AST compilation, Ruff linting, and 218 automated pytest test cases on Python 3.12+.

### 7.5 End-to-End Real Data Demonstration Script
Run the verified end-to-end real market data pipeline demonstration:
```bash
python scripts/demo_real_data_pipeline.py
```
Demonstrates:
1. Real data fetch from Yahoo Finance (NSE) for `TCS` and `RELIANCE`.
2. SHA-256 raw snapshot archival.
3. Idempotent canonical daily bar persistence.
4. Discrete cash dividend extraction and relational persistence (`TCS` ₹27.00).
5. Backward corporate action adjustment.
6. Bar integrity checks (0 anomalies).
7. Technical indicators (SMA20, RSI14).
8. Point-in-time stock screening.
9. Event-driven portfolio backtest with standard Indian delivery transaction costs.
10. Clear provenance labeling (`HISTORICAL MARKET DATA`).

