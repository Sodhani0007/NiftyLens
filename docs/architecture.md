# NiftyLens Architecture Specification

## 1. System Philosophy & Design Principles

NiftyLens is engineered as a modular, reproducible quantitative research platform for Indian equity markets. The architecture adheres to Clean Architecture principles:

- **Decoupled Responsibilities:** Ingestion, data validation, database persistence, quantitative analytics, strategy evaluation, and presentation exist in isolated layers with strict dependency direction (inward towards domain models).
- **Provider Independence:** Analytics modules never interact with raw external data formats or provider APIs directly. All data must pass through abstract adapters and canonical data contracts.
- **Fail-Fast Integrity:** Corrupt, inverted, or missing market data must never silently propagate through the platform.

---

## 2. Layered Architecture & Module Boundaries

```
[ Permitted Data Providers ] (Synthetic, Licensed APIs, Bhavcopy Archives)
             │
             ▼
[ 1. Ingestion Adapters ] ──► [ Raw Snapshot Store (SHA-256 Verified JSON) ]
             │
             ▼
[ 2. ETL & Quality Assurance ] (Normalization, Bar Invariant Contracts)
             │
             ├── Accepted Observations ──► [ 3. Storage Layer (PostgreSQL / SQLite) ]
             └── Rejected Observations ──► [ Ingestion Audit Log (Run ID, Counts) ]
```

### 2.1 Adapters (`src/niftylens/adapters`)
- **Responsibility:** Ingest market data from permitted sources (synthetic generator, licensed broker APIs, or approved historical CSV archives).
- **Core Abstraction:** `BaseDataSourceAdapter` requires implementing `fetch_daily_bars()` returning a typed `IngestionResult`.
- **Constraint:** Zero network calls in tests; external APIs must have explicit terms permitting automated data collection.

### 2.2 ETL & Normalization (`src/niftylens/etl`)
- **Responsibility:** Coerce incoming records into canonical forms, clean dates, uppercase symbols, enforce data contracts, and calculate corporate action adjustments.
- **Core Abstractions:**
  - `CanonicalDailyBar`: Pydantic model enforcing prices, volume, and high/low bounding conditions.
  - `validate_canonical_dataframe`: High-throughput vectorized checks.
  - `IngestionOrchestrator`: Coordinates fetching, archival, validation, persistence, and audit logging.
  - `BaseCorporateActionAdjuster`: Protocol for calculating unadjusted vs adjusted series.

### 2.3 Storage & Persistence (`src/niftylens/storage`)
- **Responsibility:** Database session handling, connection pooling, and typed query execution.
- **Database Strategy:**
  - Local & Testing: SQLite (`sqlite:///./data/niftylens.db` or in-memory).
  - Production: PostgreSQL with connection pooling.
- **Safety Invariant:** ORM models avoid table creation at module import time; migrations are governed strictly by Alembic (`alembic/versions/`).
- **Raw Archival:** `RawSnapshotStore` writes JSON envelopes before normalization with cryptographic SHA-256 hashes to guarantee data immutability.

---

## 3. Ingestion Pipeline & Raw Archival Flow (Phase 2)

```mermaid
sequenceDiagram
    participant User/CLI as Caller
    participant Orch as IngestionOrchestrator
    participant Adapter as BaseDataSourceAdapter
    participant Store as RawSnapshotStore
    participant Norm as MarketDataNormalizer
    participant DB as DailyBarRepository
    participant Audit as IngestionAuditRepository

    User/CLI->>Orch: ingest(symbol, start_date, end_date)
    Orch->>Orch: Validate inputs (dates, non-empty symbol)
    Orch->>Adapter: fetch_daily_bars(symbol, start_date, end_date)
    Adapter-->>Orch: IngestionResult (raw DataFrame, metadata)
    
    critical Raw Snapshot Archival
        Orch->>Store: save(IngestionResult)
        Store-->>Orch: RawSnapshot (ID, SHA-256 hash, file path)
    end

    Orch->>Norm: normalize_daily_bars(raw_df)
    Norm-->>Orch: canonical DataFrame
    Orch->>Orch: Filter accepted vs rejected observations

    alt Accepted observations > 0
        Orch->>DB: upsert_bars(accepted_rows)
        DB-->>Orch: persisted count
    end

    Orch->>Audit: record_audit(run_id, status, counts, snapshot_meta)
    Orch-->>User/CLI: IngestionReport (detailed counts, run ID, audit status)
```

### 3.1 Idempotency & Conflict Policy
Historical daily bars enforce a unique constraint on `(symbol, trade_date)`.
- **Policy:** `ON CONFLICT (symbol, trade_date) DO UPDATE`.
- Repeated execution over an existing date range updates existing records with the latest validated observations and audit timestamps without creating duplicate rows.
- Re-running an identical ingestion cycle produces zero new database rows.

### 3.2 Audit Log Status Model
Every ingestion cycle is permanently recorded in `ingestion_audit`:
- `SUCCESS`: All fetched observations passed validation contracts and were persisted.
- `PARTIAL`: Some observations failed validation; accepted rows were persisted, while rejected rows were preserved in audit logs.
- `FAILED`: Ingestion failed completely (input validation error, adapter exception, or 100% rejection).
- `EMPTY`: Valid query returned 0 business observations (e.g., weekend or official exchange trading holiday).

---

## 4. Corporate Actions & Point-in-Time Adjustment Engine (Phase 3)

### 4.1 Domain Architecture & Event Schema
Corporate actions are modeled as immutable domain events (`CorporateActionEvent`) and persisted in the `corporate_actions` relational table (`CorporateActionModel`).

Supported event types (`CorporateActionType`):
- `STOCK_SPLIT`: Sub-division of existing equity shares.
- `BONUS_ISSUE`: Capitalization of reserves into fully paid bonus equity shares.
- `CASH_DIVIDEND`: Distribution of profits per equity share.

#### Event Schema:
| Field | Type | Description |
|---|---|---|
| `event_id` | String(64) | Stable unique identifier (`{symbol}_{type}_{ex_date}`). |
| `symbol` | String(20) | Capitalized NSE/BSE instrument trading ticker. |
| `action_type` | String(30) | Corporate action category. |
| `ex_date` | Date | Effective date from which shares trade ex-entitlement. |
| `announcement_date` | Date (Optional) | Board/Exchange corporate disclosure date ($\le \text{ex\_date}$). |
| `record_date` | Date (Optional) | Cut-off date to identify entitled shareholders. |
| `payment_date` | Date (Optional) | Dividend disbursement date. |
| `ratio_numerator` | Float (Optional) | Post-event numerator (e.g., 2.0 for 2:1 split, 1.0 for 1:1 bonus). |
| `ratio_denominator`| Float (Optional) | Pre-event denominator (e.g., 1.0 for 2:1 split or 1:1 bonus). |
| `dividend_amount` | Float (Optional) | Gross dividend per share in local currency ($> 0$). |
| `currency` | String(10) | Currency code (default: `"INR"`). |
| `source` | String(50) | Provenance source identifier. |
| `is_synthetic` | Boolean | True for synthetic fixtures; False for verified real announcements. |
| `is_valid` | Boolean | Validation status flag; invalid events are excluded from adjustment. |
| `notes` | Text (Optional) | Descriptive context or corporate action commentary. |

### 4.2 Adjustment Conventions & Formulas
Adjustment is strictly **backward-looking**: historical observations strictly before the ex-date ($t < \text{ex\_date}$) are adjusted downward so that historical returns remain continuous across the corporate event. Observations on or after the ex-date ($t \ge \text{ex\_date}$) are never modified for that event.

#### Stock Splits & Bonus Issues:
- **Stock Split (e.g. 2:1, $N=2, D=1$):** Each pre-event share becomes $k = N / D$ post-event shares ($k = 2.0$).
  $$\text{Price Adjustment Factor} = \frac{1}{k} = \frac{D}{N} = 0.5$$
  $$\text{Volume Adjustment Factor} = k = \frac{N}{D} = 2.0$$
- **Bonus Issue (e.g. 1:1, $N=1, D=1$):** 1 bonus share awarded per 1 held $\implies$ holder owns $D + N$ shares per $D$ pre-event shares.
  $$\text{Effective Share Multiplier } k = \frac{D + N}{D} = 2.0$$
  $$\text{Price Adjustment Factor} = \frac{1}{k} = 0.5$$
  $$\text{Volume Adjustment Factor} = k = 2.0$$

#### Cash Dividends:
Uses backward proportional dividend adjustment relative to the previous trading session's close ($P_{\text{prev}}$):
$$\text{Dividend Factor } f_{\text{div}} = \frac{P_{\text{prev}} - D}{P_{\text{prev}}}$$
- **Volume Convention:** Volume is completely unadjusted for cash dividends (multiplier = 1.0).
- **Validation Rules:**
  - $P_{\text{prev}}$ must be strictly positive ($> 0$).
  - $D$ must be strictly positive and strictly less than $P_{\text{prev}}$ ($0 < D < P_{\text{prev}}$). If $D \ge P_{\text{prev}}$, a `CorporateActionError` is raised.
  - If no prior session exists before the ex-date, calculation is undefined and raises `CorporateActionError`.

### 4.3 Point-in-Time Correctness (`as_of_date`)
When querying historical adjusted series:
- If `as_of_date` is supplied, any action with $\text{ex\_date} > \text{as\_of\_date}$ is strictly excluded from calculation.
- This guarantees no future corporate announcements leak into earlier research backtest horizons.
- The input unadjusted `DataFrame` is never mutated in-place; a clean adjusted DataFrame with distinguished columns (`open`, `close`, `adj_open`, `adj_close`, `split_factor`, `dividend_factor`) is produced.

---

## 5. Stock Screening & Explainable Ranking Engine (Phase 5)

The screening layer (`src/niftylens/screening`) provides deterministic, point-in-time filtering and multi-factor ranking across an explicit instrument universe:

```
[ InstrumentUniverse ] ──► [ Point-in-Time Cutoff (trade_date <= as_of_date) ]
                                            │
                                            ▼
                           [ Configurable Filter Rules ]
                           - PriceAboveSma(50)
                           - SmaGoldenCross(50, 200)
                           - RsiRange(30, 70)
                           - PositiveReturn(20d)
                           - MaxVolatility(35%)
                           - MinTradedValue(1Cr)
                           - MinObservations(50)
                           - ExcludedSymbols
                                            │
                     ┌──────────────────────┴──────────────────────┐
                     ▼                                             ▼
             [ Excluded Candidates ]                       [ Eligible Candidates ]
         (Auditable Failure Reasons)                               │
                                                                   ▼
                                                       [ Cross-Sectional Ranking ]
                                                       - Factor Min-Max Normalization
                                                       - Inverted Volatility Penalty
                                                       - Weighted Composite Score
                                                       - Deterministic Tie-Breaking
                                                                   │
                                                                   ▼
                                                          [ ScreeningReport ]
```

### 5.1 Architecture Components:
- **`InstrumentUniverse`:** Explicit container managing candidate symbols and canonical bar series. Rejects duplicate symbols.
- **`BaseScreeningRule`:** Strategy interface returning typed `FilterResult` objects (`passed`, `actual_value`, `threshold_value`, `reason`).
- **`CombinationMode`:** Supports `AND` (all filters must pass) and `OR` (at least one filter must pass) semantics.
- **`CandidateRanker`:** Normalizes factors across the eligible cross-section into $[0.0, 1.0]$, applies validated weights, and sorts with deterministic tie-breaking.
- **`ScreeningReport`:** Complete audit trail capturing included candidates, ranks, composite scores, evaluated indicator values, and explicit exclusion reasons for rejected assets.

---

## 6. Phase 6 Backtesting Architecture & Portfolio Accounting

The backtesting engine (`src/niftylens/backtesting`) simulates point-in-time quantitative strategy execution under conservative execution timing conventions and real-world cash/corporate-action accounting.

```
[ Strategy / Screener ] ──► [ Decision Date T Close ] (Data strictly <= T)
                                        │
                                        ▼
                             [ Target Weight Generation ]
                                        │
                                        ▼
                             [ Order Sizing (Integer Shares) ]
                                        │
                                        ▼
                        [ Session T+1 Market Open (NEXT_OPEN) ]
                                        │
        ┌───────────────────────────────┴───────────────────────────────┐
        ▼                                                               ▼
[ Corporate Actions (Overnight) ]                              [ Order Execution ]
- Splits (Share multiplier k)                                  1. SELLs executed first (releases cash)
- Bonuses (Share bonus k)                                      2. BUYs executed second (cash reserve check)
- Cash Dividends (Credited to cash)                            3. Adverse Slippage applied
                                                               4. Indian delivery costs (STT, Stamp, GST, Brokerage)
                                                                        │
                                                                        ▼
                                                          [ Portfolio State Update ]
                                                          - Position quantity & avg cost
                                                          - Cash balance reconciliation
                                                          - Mark-to-market at T+1 Close
                                                                        │
                                                                        ▼
                                                          [ BacktestMetrics & Result ]
                                                          - CAGR, Sharpe, Sortino, MDD, Calmar
                                                          - Benchmark Tracking Error & Beta
                                                          - Provenance & Survivorship Disclaimer
```

### 6.1 Architectural Principles:
1. **Separation of Concerns:** Strategy signal logic is completely decoupled from portfolio execution and cash tracking.
2. **Conservative Timing Conventions:**
   - `NEXT_OPEN` (default): Signals generated at Day T close execute at Day T+1 Open. Eliminates closing price lookahead.
   - `SAME_CLOSE`: Models Market-on-Close (MOC) assumptions where explicitly desired.
3. **Corporate Action Non-Double-Counting:**
   - Indicators evaluate backward-adjusted price series (`adj_close`).
   - Portfolio accounting marks to market unadjusted prices ($N \times P_{\text{unadj}}$) and modifies share quantities for splits/bonuses or cash for dividends on effective ex-dates.
4. **Unleveraged Cash Delivery Constraints:**
   - Long-only delivery; shorting is disabled.
   - Sells execute before buys; purchases are capped by available cash after deducting configurable reserve buffers.
   - Shares are sized in whole integer lots.

---

## 7. Phase 7 Streamlit Research Dashboard Architecture

The Streamlit dashboard (`src/niftylens/app/`) provides an interactive quantitative research interface on top of the existing NiftyLens engine stack without duplicating core calculations or domain business logic.

```
┌────────────────────────────────────────────────────────────────────────┐
│                   Streamlit Research Dashboard (UI Layer)              │
│                                                                        │
│  [ Overview ]  [ Market Explorer ]  [ Stock Screener ]                 │
│  [ Backtesting Lab ]  [ Performance Tear-Sheet ]  [ Ledger & Export ]  │
└───────────────────────────────────┬────────────────────────────────────┘
                                    │ Direct invocation (No duplicates)
                                    ▼
┌────────────────────────────────────────────────────────────────────────┐
│                   Underlying Domain & Service Engines                  │
│                                                                        │
│  Phase 1-3 Ingestion & Adjuster  ──► IngestionOrchestrator, DB Repos   │
│  Phase 4 Financial Analytics     ──► Moving Averages, RSI, MACD, Vol   │
│  Phase 5 Screening & Ranking     ──► StockScreener, InstrumentUniverse │
│  Phase 6 Event-Driven Backtest   ──► BacktestEngine, CostModel         │
└────────────────────────────────────────────────────────────────────────┘
```

### 7.1 Component Organization:
- **`src/niftylens/app/main.py`:** Application entrypoint, responsive navigation sidebar, state bootstrap, and global quantitative disclaimers.
- **`src/niftylens/app/state.py`:** Centralized session state management, cached read queries with strict scope invalidation, and synthetic universe seeding orchestrator.
- **`src/niftylens/app/pages/`:**
  - `overview.py`: System health, data source provenance, available symbol universe, and recent ingestion audit trail.
  - `market_explorer.py`: Interactive Plotly candlestick/volume charts, adjusted/unadjusted toggle, analytics overlays, and corporate action markers.
  - `screener.py`: Point-in-time cross-sectional filtering, rule combinators (`AND`/`OR`), factor weights, transparent score breakdown, and exclusion audit.
  - `backtest_lab.py`: Interactive parameterization of backtest simulations, execution timing conventions (`NEXT_OPEN` vs `SAME_CLOSE`), and Indian transaction cost presets.
  - `performance.py`: Institutional tear-sheet displaying equity curves vs benchmark, drawdown analysis, monthly return heatmaps, and risk metrics with safe N/A handling.
  - `ledger.py`: Chronological trade fill logs, daily cash/equity accounting history, corporate action log, and CSV export capabilities.
- **`src/niftylens/app/components/`:**
  - `charts.py`: Reusable, vectorized Plotly visualizations.
  - `disclaimers.py`: Mandatory survivorship bias banners, synthetic data provenance tags, and timing convention explanations.
  - `metrics_cards.py`: Institutional metric cards with strict `N/A` handling for undefined mathematical quantities (no fabricated zeroes).

### 7.2 Quantitative Integrity Guarantees:
1. **Zero UI Duplication:** UI renderers never compute moving averages, RSI, portfolio balances, or backtest metrics. They delegate strictly to underlying domain services.
2. **Point-in-Time Discipline:** Screening and backtesting UI components require explicit cutoff dates and universe definitions to prevent lookahead data leakage.
3. **Transparent Data Provenance:** Synthetic fixture runs are prominently labeled with warning banners across every page.
4. **Survivorship Bias Warnings:** Prominently displayed on all backtesting and screening views acknowledging the current lack of historical constituent tracking.

---

## 8. Phase 8 Verified Real-Data Integration & Production Compatibility

### 8.1 Real Market Data Pipeline Architecture
```mermaid
flowchart TD
    YF[Yahoo Finance Chart v8 API] -->|Raw JSON / IST Bars| YFA[YahooFinanceAdapter]
    YFA -->|Unmodified Payload| SS[RawSnapshotStore]
    SS -->|Cryptographic SHA-256| JSON[(data/raw/*.json)]
    YFA -->|Corporate Actions| CAR[CorporateActionRepository]
    YFA -->|Canonical OHLCV| ORCH[IngestionOrchestrator]
    ORCH -->|Idempotent Upsert| DBR[DailyBarRepository]
    DBR -->|Canonical Daily Bars| SQL[(daily_bars Table)]
    SQL & CAR --> CAA[CorporateActionAdjuster]
    CAA -->|Point-in-Time Adjusted Series| PIT[PointInTimeUniverseManager]
    PIT --> SCR[StockScreener]
    PIT --> BTE[BacktestEngine]
    SCR & BTE --> UI[Streamlit Research Dashboard]
```

### 8.2 Data Reconciliation & Invariant Verification
- **`HistoricalDataReconciler` (`src/niftylens/etl/reconciliation.py`):** Provides automated verification of downloaded bars against independent authoritative references (e.g. exchange bhavcopy archives).
- **Invariant Validation:** Vectorized bar checks ensure mathematical integrity ($H \ge \max(O, C)$, $L \le \min(O, C)$, $P > 0$, $V \ge 0$). Discrepancies exceeding configurable tolerance thresholds generate structured `DiscrepancyRecord` entries and fail-fast reconciliation reports.

### 8.3 Point-in-Time Universe & Survivorship Bias Management
- **`PointInTimeUniverseManager` (`src/niftylens/screening/constituents.py`):** Tracks effective-dated index constituent tenures (`effective_from`, `effective_to`).
- **Methodological Separation:** Explicitly distinguishes fixed modern candidate universes (`UniverseType.STATIC_FIXED_UNIVERSE`) from historically reconstituted point-in-time index memberships (`UniverseType.POINT_IN_TIME_DYNAMIC`).

### 8.4 Database Portability
- **PostgreSQL & SQLite Dual Compatibility:** Dialect-specific upserts (`ON CONFLICT (symbol, trade_date) DO UPDATE`) ensure idempotent ingestion across both SQLite and PostgreSQL. Verified via `tests/integration/test_postgres_compatibility.py`.

