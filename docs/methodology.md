# NiftyLens Quantitative Analytics & Backtesting Methodology

## 1. Planned Financial & Technical Metrics

NiftyLens plans to implement the following quantitative analytics in subsequent milestones:

### 1.1 Technical Analytics (Milestone 5)
- **Simple Moving Average (SMA) & Exponential Moving Average (EMA):**
  $$\text{EMA}_t = \alpha \cdot P_t + (1 - \alpha) \cdot \text{EMA}_{t-1}, \quad \alpha = \frac{2}{N + 1}$$
- **Relative Strength Index (RSI):** Wilder's smoothed 14-period RSI:
  $$\text{RSI} = 100 - \left(\frac{100}{1 + \text{RS}}\right)$$
- **Moving Average Convergence Divergence (MACD):** 12-day EMA minus 26-day EMA with 9-day signal line.
- **Average True Range (ATR):** 14-period True Range moving average measuring volatility.
- **Bollinger Bands:** 20-period SMA $\pm 2$ standard deviations.

### 1.2 Risk & Performance Metrics (Milestone 6)
- **Compound Annual Growth Rate (CAGR):**
  $$\text{CAGR} = \left(\frac{V_f}{V_i}\right)^{1 / Y} - 1$$
- **Sharpe Ratio:**
  $$\text{Sharpe} = \frac{\mathbb{E}[R_p - R_f]}{\sigma_p} \times \sqrt{252}$$
- **Maximum Drawdown (MDD):** Peak-to-trough decline over portfolio equity history.
- **Indian Market Transaction Costs:**
  - Securities Transaction Tax (STT): 0.1% on delivery turnover.
  - Exchange turnover fees: ~0.00345%.
  - Brokerage + 18% GST on brokerage/exchange fees.
  - Slippage model: Basis-point penalty based on volume participation.

---

---

## 2. Corporate Actions Adjustment Methodology (Milestone 3)

### 2.1 Backward Adjustment Rationale
In quantitative research, raw prices cannot be used directly in time series models because corporate actions create artificial price jumps that do not reflect true economic loss or gain.

NiftyLens applies **backward adjustment**:
- Historical prices before the ex-date ($t < \text{ex\_date}$) are adjusted to align with current trading levels.
- Current and post-event prices ($t \ge \text{ex\_date}$) remain unadjusted.
- This ensures that percentage returns across any time window are continuous and economically meaningful.

### 2.2 Mathematical Adjustment Rules

#### Splits & Bonus Issues
Let $P_t = (O_t, H_t, L_t, C_t)$ be the raw OHLC prices and $V_t$ be the raw volume on trading session $t$.
For an effective share multiplier $k$:
- Stock Split with ratio $N:D$:
  $$k = \frac{N}{D}$$
- Bonus Issue with ratio $N:D$ ($N$ bonus shares for each $D$ held):
  $$k = \frac{D + N}{D}$$

For all sessions $t < \text{ex\_date}$:
$$P_t^{\text{adj}} = P_t \times \left(\frac{1}{k}\right)$$
$$V_t^{\text{adj}} = \text{round}\left(V_t \times k\right)$$

#### Cash Dividends
For a cash dividend of amount $D$ per share with ex-date $T_{\text{ex}}$, let $P_{\text{prev}}$ be the raw closing price of the latest trading session immediately prior to $T_{\text{ex}}$ ($t_{\text{prev}} < T_{\text{ex}}$).

The backward adjustment factor is:
$$f_{\text{div}} = \frac{P_{\text{prev}} - D}{P_{\text{prev}}}$$

For all sessions $t < T_{\text{ex}}$:
$$P_t^{\text{adj}} = P_t \times f_{\text{div}}$$
Volume remains unadjusted ($V_t^{\text{adj}} = V_t$).

### 2.3 Boundary Conditions & Validation Invariants
The adjustment engine strictly enforces:
1. $P_{\text{prev}} > 0$: Previous session close must be positive.
2. $0 < D < P_{\text{prev}}$: Dividend must be positive and strictly smaller than the prior close. Dividends $\ge P_{\text{prev}}$ are rejected.
3. No Lookahead Leakage: With `as_of_date = T`, any event with $\text{ex\_date} > T$ is strictly excluded.

### 2.4 Research Convention & Vendor Disclaimer
> [!NOTE]
> Different financial data vendors (Bloomberg, Refinitiv, NSE Bhavcopy, Yahoo Finance) use slightly differing adjustment methodologies:
> - Some vendors adjust for cash dividends only when the dividend yield exceeds an extraordinary threshold (e.g., $>2\%$ or $>5\%$).
> - Other vendors distinguish price-return series (split-only adjusted) from total-return series (split and dividend adjusted).
>
> In NiftyLens, the adjustment layer provides explicit breakdown factors (`split_factor`, `dividend_factor`, `cumulative_factor`) so researchers can choose between split-adjusted prices and total-return adjusted series. This implementation is an institutional quantitative research convention, not a claim of exact vendor parity.

## 3. Financial Analytics Engine Methodology (Phase 4)

### 3.1 Input Contracts & Immutability
The analytics layer (`niftylens.analytics`) enforces strict data quality invariants via `validate_analytics_input`:
- **Caller Non-Mutation:** The caller's input DataFrame is never modified; calculations operate on validated copies.
- **Strict Chronological Ordering:** Records are sorted by `trade_date`.
- **Uniqueness:** Duplicate trade dates are strictly rejected rather than silently aggregated.
- **Finite Positive Prices:** All price series (`open`, `high`, `low`, `close`, or target price column) must be strictly positive ($P_t > 0$) and finite (no NaN, Inf, -Inf). Missing sessions are never forward-filled or fabricated.
- **Price Basis Choice:** Callers explicitly specify the price basis (`close` for unadjusted/split-adjusted price return, or `adj_close` for total return).

### 3.2 Returns & Performance Metrics
- **Daily Simple Returns:**
  $$R_t = \frac{P_t - P_{t-1}}{P_{t-1}} = \frac{P_t}{P_{t-1}} - 1 \quad (R_0 = \text{NaN})$$
- **Daily Logarithmic Returns:**
  $$r_t = \ln\left(\frac{P_t}{P_{t-1}}\right) = \ln(P_t) - \ln(P_{t-1}) \quad (r_0 = \text{NaN})$$
  Additivity property: $\sum_{t=1}^T r_t = \ln(P_T / P_0)$.
- **Cumulative Return Series:**
  $$\text{CumRet}_t = \frac{P_t}{P_0} - 1 \quad (\text{CumRet}_0 = 0.0)$$
- **Rolling Period Returns:**
  $$\text{RollingRet}_t(w) = \frac{P_t - P_{t-w}}{P_{t-w}}$$
- **Total Period Return:**
  $$\text{TotalRet} = \frac{P_{\text{end}} - P_{\text{start}}}{P_{\text{start}}}$$
- **Annualized Volatility:**
  $$\sigma_{\text{ann}} = \sigma_{\text{daily}} \times \sqrt{252}$$
  where $\sigma_{\text{daily}}$ is the sample standard deviation with $\text{ddof}=1$. Indian equity market calendar convention assumes 252 active trading sessions per year.
- **Drawdown Series & Maximum Drawdown (MDD):**
  $$\text{Peak}_t = \max_{s \le t} P_s, \quad \text{Drawdown}_t = \frac{P_t - \text{Peak}_t}{\text{Peak}_t} \le 0.0$$
  $$\text{MDD} = \min_{t} \text{Drawdown}_t$$

### 3.3 Trend Indicators
- **Simple Moving Average (SMA):**
  $$\text{SMA}_t(w) = \frac{1}{w} \sum_{i=0}^{w-1} P_{t-i}$$
  Trailing window only; the first $w-1$ observations are NaN.
- **Exponential Moving Average (EMA):**
  $$\text{EMA}_t = \alpha P_t + (1 - \alpha) \text{EMA}_{t-1}, \quad \alpha = \frac{2}{\text{span} + 1}$$
  Initialized recursively with $\text{EMA}_0 = P_0$ (Pandas `adjust=False`).

### 3.4 Momentum Indicators
- **Relative Strength Index (RSI - Wilder's 14):**
  $$\Delta_t = P_t - P_{t-1}, \quad U_t = \max(\Delta_t, 0), \quad D_t = \max(-\Delta_t, 0)$$
  First Average ($t = \text{period}$):
  $$\bar{U} = \frac{1}{\text{period}}\sum_{i=1}^{\text{period}} U_i, \quad \bar{D} = \frac{1}{\text{period}}\sum_{i=1}^{\text{period}} D_i$$
  Wilder's Smoothing ($t > \text{period}$):
  $$\bar{U}_t = \frac{\bar{U}_{t-1} \times (\text{period}-1) + U_t}{\text{period}}, \quad \bar{D}_t = \frac{\bar{D}_{t-1} \times (\text{period}-1) + D_t}{\text{period}}$$
  $$\text{RS}_t = \frac{\bar{U}_t}{\bar{D}_t}, \quad \text{RSI}_t = 100 - \frac{100}{1 + \text{RS}_t}$$
  *Boundary conventions:* Flat prices ($\bar{U} = \bar{D} = 0$) yield $\text{RSI} = 50.0$. Sustained gains ($\bar{D} = 0$) yield $100.0$. Sustained losses ($\bar{U} = 0$) yield $0.0$.
- **Moving Average Convergence Divergence (MACD):**
  $$\text{MACD Line}_t = \text{EMA}_{12}(P_t) - \text{EMA}_{26}(P_t)$$
  $$\text{Signal Line}_t = \text{EMA}_9(\text{MACD Line}_t)$$
  $$\text{MACD Histogram}_t = \text{MACD Line}_t - \text{Signal Line}_t$$

### 3.5 Volatility Indicators
- **Average True Range (ATR - Wilder's 14):**
  $$\text{TR}_t = \max(H_t - L_t, |H_t - C_{t-1}|, |L_t - C_{t-1}|) \quad (\text{TR}_0 = H_0 - L_0)$$
  $$\text{ATR}_t = \frac{\text{ATR}_{t-1} \times 13 + \text{TR}_t}{14}$$
- **Bollinger Bands:**
  $$\text{Middle Band}_t = \text{SMA}_{20}(P_t)$$
  $$\text{Upper Band}_t = \text{Middle}_t + 2\sigma_t, \quad \text{Lower Band}_t = \text{Middle}_t - 2\sigma_t$$
  $$\text{Bandwidth}_t = \frac{\text{Upper}_t - \text{Lower}_t}{\text{Middle}_t}, \quad \%B_t = \frac{P_t - \text{Lower}_t}{\text{Upper}_t - \text{Lower}_t}$$

### 3.6 Benchmark-Relative Metrics
- **Strict Session Alignment:** Asset and benchmark series are inner-joined on common trading session dates (`trade_date`).
- **Sample Beta:**
  $$\beta = \frac{\text{Cov}(R_{\text{asset}}, R_{\text{bench}})}{\text{Var}(R_{\text{bench}})}$$
- **Pearson Correlation:**
  $$\rho = \frac{\text{Cov}(R_{\text{asset}}, R_{\text{bench}})}{\sigma_{\text{asset}} \sigma_{\text{bench}}}$$
- **Tracking Error & Information Ratio:**
  $$\text{TE}_{\text{ann}} = \sigma(R_{\text{asset}} - R_{\text{bench}}) \times \sqrt{252}$$
  $$\text{IR} = \frac{\text{AnnRet}_{\text{asset}} - \text{AnnRet}_{\text{bench}}}{\text{TE}_{\text{ann}}}$$
- Minimum sample size: Requires at least 20 overlapping sessions; otherwise raises `InsufficientDataError`.

### 3.7 Lookahead-Leakage Prevention
All rolling windows and EMA recursions are strictly trailing ($t-w \dots t$). No future observations, centered windows, or retrospective backfilling are permitted. Appending future sessions never mutates historical indicator values.

---

## 4. Stock Screening & Explainable Ranking Methodology (Phase 5)

### 4.1 Filter Rules & Threshold Formulations
The screening engine applies configurable quantitative filter rules across the instrument universe:
1. **Price Above SMA:**
   $$P_{\text{eval}} > \text{SMA}_w(P)$$
2. **SMA Trend Crossover (Golden Cross):**
   $$\text{SMA}_{\text{fast}}(P) > \text{SMA}_{\text{slow}}(P) \quad (\text{fast} < \text{slow})$$
3. **RSI Range:**
   $$\text{RSI}_{\min} \le \text{RSI}_{14}(P) \le \text{RSI}_{\max}$$
4. **Positive Rolling Return:**
   $$\text{RollingRet}_w(P) = \frac{P_t - P_{t-w}}{P_{t-w}} \ge \text{Threshold}$$
5. **Maximum Annualized Volatility:**
   $$\sigma_{\text{ann}} = \sigma_{\text{daily}} \times \sqrt{252} \le \sigma_{\max}$$
6. **Minimum Average Traded Value (Liquidity Proxy):**
   $$\overline{\text{Turnover}}_w = \frac{1}{w} \sum_{i=0}^{w-1} (P_{t-i} \times V_{t-i}) \ge \text{MinTurnover}$$
   *Liquidity Proxy Documentation:* Daily traded value is computed from price and volume. If volume data is missing or non-positive, the candidate fails with an explicit diagnostic reason.
7. **Minimum History:**
   $$\text{Count}(t) \ge N_{\min}$$
8. **Explicit Symbol Exclusions:**
   $$\text{Symbol} \notin \text{ExclusionSet}$$

### 4.2 Multi-Factor Scoring & Ranking
Eligible candidates that satisfy filter criteria are ranked using cross-sectional factor normalization:
- **Supported Factors:**
  - Momentum: 20-day historical return.
  - Trend Strength: Relative distance from SMA(50), $(P - \text{SMA}_{50}) / \text{SMA}_{50}$.
  - Volatility Penalty: Historical annualized volatility (inverted so lower volatility scores higher).
  - Liquidity: Logarithm of 20-day average daily turnover $\ln(\overline{\text{Turnover}}_{20})$.
- **Cross-Sectional Min-Max Normalization:**
  $$Z_k = \frac{X_k - \min(X)}{\max(X) - \min(X)} \in [0.0, 1.0]$$
  *Zero-Variance Fallback:* If all candidates have identical factor values ($\max(X) - \min(X) < 10^{-12}$), all candidates receive $Z_k = 0.5$.
  *Inverted Factors:* For volatility penalty, $Z_k = 1.0 - Z_k$.
- **Composite Score:**
  $$\text{Score} = \sum_{k} w_k \cdot Z_k \quad \left(\sum_k w_k = 1.0, \, w_k \ge 0\right)$$
- **Deterministic Tie-Breaking Rule:**
  Candidates are sorted in descending order by:
  1. Composite score (rounded to 6 decimal places).
  2. Raw momentum score (rounded to 6 decimal places).
  3. Symbol string alphabetically ascending (e.g. `INFY` before `TCS`).

### 4.3 Research & Compliance Disclaimers
> [!CAUTION]
> Quantitative screening rankings are descriptive cross-sectional sortings based on historical market data. They do NOT predict future performance, constitute investment recommendations, or guarantee profitability. Factor effectiveness must be evaluated through rigorous, transaction-cost-aware historical backtesting.

---

## 5. Phase 6 Backtesting & Portfolio Accounting Methodology

### 5.1 Simulation Timing Conventions & Lookahead Prevention
- **`NEXT_OPEN` (Primary realistic execution convention):**
  - Session $T$ Close: Strategy signals and target weights are computed strictly using closing data up to session $T$. Target orders are generated and queued in `PENDING` state.
  - Session $T+1$ Open: Pending orders execute against the opening price of Day $T+1$ ($P_{\text{open}}$). Adverse slippage and transaction costs are deducted immediately.
  - Session $T+1$ Close: Portfolio is marked to market using Day $T+1$ unadjusted closing prices ($P_{\text{close}}$).
  - Lookahead Prevention: Strictly prevents using Day $T+1$ information to determine Day $T$ decisions or Day $T+1$ open orders. Modifying future data has zero impact on past snapshots or fills.
- **`SAME_CLOSE` (Market-on-Close convention):**
  - Assumes Market-on-Close (MOC) execution before the trading session cutoff.
  - Warning: If a strategy calculates a signal based on the session's final closing price, placing an order to execute at that exact closing price represents an idealized liquidity assumption.

### 5.2 Transaction Cost Modeling
- **Brokerage:** Configurable percentage (e.g. 0.03%) with optional flat ceiling (`brokerage_max_per_order`, e.g. ₹20/order).
- **Securities Transaction Tax (STT):** Delivery equity rate of 0.10% on gross buy turnover and 0.10% on gross sell turnover.
- **Exchange & Regulatory Charges:** NSE transaction fee (0.00345%) and SEBI regulatory turnover charge (0.0001%).
- **Stamp Duty:** 0.015% on delivery buy turnover (0.0% on sell).
- **GST:** 18% applied to service charges (Brokerage + Exchange Fees + SEBI Fees).
- **Slippage:** Configurable adverse price slippage in basis points ($1 \text{ bp} = 0.0001$):
  - Buy execution price: $P_{\text{exec}} = P_{\text{raw}} \cdot (1 + \text{slippage})$.
  - Sell execution price: $P_{\text{exec}} = P_{\text{raw}} \cdot (1 - \text{slippage})$.
- **Disclaimer:** The default delivery cost schedule represents an institutional approximation of Indian discount broking rates, not a universal guarantee of real-world broker execution.

### 5.3 Corporate Action Processing & Accounting Invariants
- **Timing:** Corporate actions effective on session $T$ (ex-date) apply to overnight holdings carried into session $T$ *before* any intraday trades for session $T$ execute.
- **Deterministic Action Precedence:** When multiple corporate actions share the exact same ex-date, they are evaluated in strict deterministic order:
  $$\text{DIVIDEND} \longrightarrow \text{SPLIT} \longrightarrow \text{BONUS} \longrightarrow \text{RIGHTS}$$
  Ties are broken deterministically by symbol and event ID.
- **Fractional Share Conservation:** Whole integer shares are credited to position holdings. Any fractional share entitlement is compensated via cash-in-lieu ($C = \text{fraction} \times P_{\text{ex}}$) credited to the portfolio cash balance, ensuring zero economic value is lost to integer truncation.
- **Unadjusted Valuation & Dividend Separation:** Signals use point-in-time adjusted prices (`adj_close`), while portfolio accounting marks to market unadjusted prices ($N \cdot P_{\text{close}}$) and credits cash dividends directly to the cash account, eliminating double-counting.

### 5.4 Performance Metric Mathematical Formulas
Internal consistency requires periodic returns and aligned annualization factors:
- **Cumulative Return:** $R = \frac{V_{\text{final}} - V_{\text{initial}}}{V_{\text{initial}}}$
- **CAGR:** $(V_{\text{final}} / V_{\text{initial}})^{\frac{252}{N}} - 1$ (for $N \ge 5$).
- **Annualized Volatility:** $\sigma_{\text{annualized}} = \sigma_{\text{daily}} \times \sqrt{252}$.
- **Daily Risk-Free Rate:** $r_{f, \text{daily}} = (1 + r_f)^{\frac{1}{252}} - 1$.
- **Periodic Excess Returns:** $r_{e, t} = R_{p, t} - r_{f, \text{daily}}$.
- **Sharpe Ratio:**
  $$\text{Sharpe} = \frac{\text{mean}(r_e)}{\sigma_{\text{daily}}} \times \sqrt{252}$$
- **Downside Deviation:**
  $$\text{DD} = \sqrt{\frac{1}{N} \sum_{t=1}^N \min(0, r_{e, t})^2}$$
- **Sortino Ratio:**
  $$\text{Sortino} = \frac{\text{mean}(r_e)}{\text{DD}} \times \sqrt{252}$$
- **Maximum Drawdown (MDD):** $\max_t \left( \frac{\text{Peak}_t - V_t}{\text{Peak}_t} \right)$.
- **Calmar Ratio:** $\text{Calmar} = \frac{\text{CAGR}}{\text{MDD}}$.
- **Periodic Active Returns:** $r_{a, t} = R_{p, t} - R_{b, t}$.
- **Tracking Error:** $\text{TE} = \sigma(r_a) \times \sqrt{252}$.
- **Information Ratio:**
  $$\text{IR} = \frac{\text{mean}(r_a)}{\sigma(r_a)} \times \sqrt{252}$$
- **Beta:** $\beta = \frac{\text{Cov}(R_p, R_b)}{\text{Var}(R_b)}$.
- **Correlation:** $\rho = \text{Corr}(R_p, R_b)$.
- **Profit Factor:** $\frac{\sum \text{Gains}}{\sum |\text{Losses}|}$.
- **Edge Case Policy:** Ratios return `None` when sample sizes are inadequate, volatility is zero, or downside deviation is zero, preventing deceptive division-by-zero artifacts.

### 5.5 Research Limitations & Survivorship Bias
> [!CAUTION]
> Historical index constituent tracking is currently unavailable in the local database schema. Backtests operating on a fixed candidate universe are subject to survivorship bias. Survivorship-bias-free historical backtesting cannot be claimed until point-in-time index constituent membership tables are integrated.

---

## 6. Implementation Status Notice

> [!IMPORTANT]
> - **Phase 1:** Engineering skeleton, settings, logging, and data contracts *(Verified)*
> - **Phase 2:** Ingestion orchestration, raw snapshot archival, and audit trail *(Verified & Hardened)*
> - **Phase 3:** Corporate actions adjustment, validation models, and point-in-time calculation engine *(Verified & Hardened)*
> - **Phase 4:** Financial analytics engine: returns, performance, trend, momentum, volatility, and benchmark-relative metrics *(Verified)*
> - **Phase 5:** Stock screening, explainable ranking, universe management, and lookahead-leakage prevention *(Verified with 138 passing tests)*
> - **Phase 6:** Event-driven backtesting, portfolio accounting, corporate actions reconciliation, and strategy validation *(Completed)*
> - **Phase 6.1:** Quantitative Correctness Audit and Backtesting Hardening: periodic return Sharpe/Sortino/IR formulas, fractional share cash-in-lieu, deterministic corporate action ordering, input validation, and corporate-action-aware trade PnL *(Verified with 188 passing tests, 92.56% coverage)*
> - **Phase 7:** Streamlit Research Dashboard: multi-page interactive interface for market exploration, factor screening, strategy backtesting, performance tear-sheets, and portfolio ledgers *(Verified with 202 passing tests, 85.00% coverage)*

---

## 7. Streamlit Research Dashboard Quantitative Integrity Methodology (Phase 7)

### 7.1 Separation of Interface and Quantitative Computation
The Streamlit application layer strictly forbids re-implementing or duplicating quantitative business logic:
- Chart overlays use outputs from `niftylens.analytics` (`calculate_sma`, `calculate_ema`, `calculate_rsi`, `calculate_macd`, `calculate_bollinger_bands`).
- Cross-sectional filtering and ranking invoke `niftylens.screening.StockScreener`.
- Strategy simulations invoke `niftylens.backtesting.BacktestEngine`.
- Metric tear-sheets format `niftylens.backtesting.BacktestMetrics` without recalculating ratios.

### 7.2 Safe Representation of Undefined Metrics
Financial ratios often have singular or undefined domains (e.g. division by zero downside deviation, fewer than 5 observations for CAGR, zero trading volume).
- **Rule:** Undefined or non-finite values (`None`, `NaN`, `Inf`) are displayed as explicit `N/A` indicators.
- **Prohibition:** Under no circumstances are undefined metrics converted to `0.0%` or `0.00`, as doing so deceives researchers into interpreting zero risk or zero excess return.

### 7.3 Point-in-Time Constraint Enforcement in Interactive Controls
All interactive screener and backtest controls require explicit date boundary configurations:
- Future observations after the specified `as_of_date` are strictly excluded before candidate universe ingestion.
- Corporate action adjustments are restricted to events effective on or prior to the chosen evaluation date.

### 7.4 Mandatory Visual Compliance Disclaimers
1. **Survivorship Bias Warning:** Every backtesting and screening page displays a clear banner highlighting the lack of point-in-time constituent membership tables in the current database schema.
2. **Synthetic Data Provenance Tag:** Algorithmically generated price fixtures are visibly tagged as `SYNTHETIC FIXTURE RUN` to prevent confusion with actual market observations.
3. **Execution Convention Disclosure:** The operational implications of `NEXT_OPEN` (realistic execution) vs `SAME_CLOSE` (idealized MOC assumption) are explicitly surfaced next to backtest parameters and output tear-sheets.

---

## 8. Verified Real-Data Integration & Reconciliation Methodology (Phase 8)

### 8.1 Market Data Provider Selection Rationale
- **Selected Provider:** Yahoo Finance Chart v8 API (`YahooFinanceAdapter`).
- **Identifier Convention:** National Stock Exchange of India (NSE) symbols with `.NS` suffix (e.g. `TCS.NS`, `RELIANCE.NS`) and NSE benchmark index `^NSEI`.
- **Currency & Timestamps:** All prices quoted in Indian Rupees (INR); UTC trading timestamps mapped to Indian Standard Time (IST, UTC+05:30) trading sessions.
- **Corporate Action Extraction:** Automatically extracts cash dividends with ex-dates and discrete amounts in INR, plus stock split ratios from the provider metadata envelope.

### 8.2 Data Reconciliation & Invariant Auditing
- **Tolerance Thresholds:** `HistoricalDataReconciler` applies a configurable percentage tolerance ($\le 0.5\%$ default) to evaluate discrepancies against independent reference datasets (e.g. exchange bhavcopy archives).
- **Mathematical Invariant Checks:**
  1. $P_t > 0$ for all OHLC fields.
  2. $H_t \ge \max(O_t, C_t)$ (High must bound session trades).
  3. $L_t \le \min(O_t, C_t)$ (Low must bound session trades).
  4. $V_t \ge 0$ (Volume non-negativity).
  5. Chronological continuity with duplicate session detection.

### 8.3 Point-in-Time Universe & Survivorship Bias Management
- **Methodological Rule:** Evaluating backtests on modern index constituents introduces survivorship bias by omitting historical constituents that were subsequently delisted or dropped.
- **Implementation:** `PointInTimeUniverseManager` models historical constituent tenures with `effective_from` and `effective_to` dates. When evaluating historical dates, only instruments active on `as_of_date` are admitted into the eligible universe.
- **Compliance Display:** If backtesting uses a fixed basket, the platform issues an explicit `SURVIVORSHIP BIAS WARNING`. Real point-in-time reconstituted backtests are marked with verified point-in-time provenance.



