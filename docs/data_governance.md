# NiftyLens Data Governance & Compliance Policy

## 1. Legal & Regulatory Compliance

### 1.1 Scraping & Terms of Service Restrictions
- **NSE & BSE Live Sites:** Automated, unauthenticated web scraping of live National Stock Exchange (`nseindia.com`) or Bombay Stock Exchange (`bseindia.com`) portals is strictly prohibited by their respective terms of service.
- **Permitted Data Sources Only:** Data ingestion into NiftyLens is restricted to:
  1. Deterministic synthetic generators for testing, CI/CD, and portfolio demonstration.
  2. Documented, authorized broker/market data APIs under registered developer agreements (e.g., Zerodha Kite Connect, Upstox API, Angel One SmartAPI, Dhan).
  3. Formally licensed historical datasets and public regulatory research archives explicitly permitting automated ingestion.

### 1.2 Truth in Data & Research Integrity
- **No Fabricated Market Data:** Real market observations must never be synthesized or falsified.
- **Labeling of Synthetic Fixtures:** Any algorithmically generated fixture must be explicitly labeled with `source="SYNTHETIC"` and `is_synthetic=True`. Synthetic datasets are designed strictly to validate data pipelines and mathematical algorithms.

---

## 2. Provenance & Auditability

Every ingested market observation carries immutable audit metadata:
1. `source`: Machine-readable provider identifier (e.g., `SYNTHETIC`, `BROKER_API`).
2. `retrieved_at`: UTC timestamp of the extraction event.
3. `trade_date`: Official session date.
4. `checksum`: Hash of raw ingested record to verify downstream immutability.

Raw data snapshots are archived in `data/raw/` (or designated object storage) in their original format prior to any normalization or cleaning.

---

## 3. Point-in-Time Data Policy (Fundamental Analytics & Backtesting)

A primary flaw in quantitative research is **lookahead bias** (using information before it was knowable in the real world). NiftyLens enforces a strict point-in-time invariant:

### 3.1 Filing Date Precedence over Period End Date
- Financial statements have two distinct dates:
  1. `period_end_date`: The accounting cut-off (e.g., 31-March-2024 for Q4/Annual).
  2. `filing_date`: The exact date and time the financial report was officially published and submitted to stock exchanges.
- **The Invariant:** In any historical query or backtesting simulation as of date $T$:
  $$\text{Visible Financial Statement}(T) \iff \text{filing\_date} \le T$$
  Evaluating metrics based on `period_end_date` prior to `filing_date` constitutes future data leakage and is strictly prohibited in NiftyLens.

---

## 4. Corporate Action Adjustment Policy

1. **Preservation of Raw Truth:** All historical trades, order book simulations, and volume analytics require unadjusted price observations. The database preserves unadjusted OHLCV as the primary record.
2. **Dynamic / View-Based Adjustment:** Adjusted prices for returns, momentum indicators, and trend analysis are derived through explicit adjustment multipliers.
3. **Double-Adjustment Prevention:** Ingestion adapters must assert whether raw data is already adjusted by the provider to avoid compounding adjustment factors.
