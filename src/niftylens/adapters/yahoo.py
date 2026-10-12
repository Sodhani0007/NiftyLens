"""Yahoo Finance market data adapter for historical Indian equities (NSE/BSE).

Provider Permissions & Intended Use:
    - This adapter accesses the publicly reachable Yahoo Finance Chart v8 endpoint
      (https://query1.finance.yahoo.com/v8/finance/chart/{ticker}).
    - This endpoint is an unofficial, undocumented web endpoint backing Yahoo web charts,
      NOT a commercially licensed, exchange-certified, or SLA-backed market data feed.
    - Intended use is strictly restricted to non-commercial research, academic evaluation,
      and quantitative prototyping.
    - Production and institutional deployments must substitute this adapter with an authorized,
      commercially licensed market data feed (e.g. NSE Data & Analytics Bhavcopy subscription
      or an authorized Indian broker REST API under commercial terms).
"""

from datetime import UTC, date, datetime, time, timedelta, timezone
from typing import Any

import pandas as pd
import requests

from niftylens.adapters.base import BaseDataSourceAdapter
from niftylens.common.exceptions import (
    ProviderConnectionError,
    ProviderDataNotFoundError,
    ProviderRateLimitError,
)
from niftylens.common.logger import logger
from niftylens.common.types import (
    CorporateActionType,
    Exchange,
    IngestionResult,
    IngestionStatus,
    InstrumentMetadata,
)
from niftylens.etl.corporate_actions import CorporateActionEvent

# Indian Standard Time (UTC+05:30)
IST_TZ = timezone(timedelta(hours=5, minutes=30))

DEFAULT_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/124.0.0.0 Safari/537.36 NiftyLens/0.1"
)


class YahooFinanceAdapter(BaseDataSourceAdapter):
    """Adapter fetching real historical daily market data from Yahoo Finance for research.

    Capabilities:
        - Daily OHLCV series for National Stock Exchange (NSE) and Bombay Stock Exchange (BSE).
        - Benchmark indices coverage (e.g. '^NSEI' for NIFTY 50, '^BSESN' for SENSEX).
        - Point-in-time corporate action extraction (cash dividends and stock splits).
        - Explicit data provenance flagging (`is_synthetic=False`, `source='YAHOO_FINANCE'`).

    Notice:
        Yahoo Finance is not a formally licensed data provider. Data from this adapter
        is strictly intended for research and strategy development.
    """

    BASE_URL = "https://query1.finance.yahoo.com/v8/finance/chart"

    def __init__(
        self,
        session: requests.Session | None = None,
        timeout: float = 15.0,
        user_agent: str = DEFAULT_USER_AGENT,
    ) -> None:
        """Initialize the adapter with optional HTTP session and timeout."""
        self.timeout = timeout
        self.user_agent = user_agent
        self._session = session or requests.Session()
        if hasattr(self._session, "headers") and hasattr(self._session.headers, "update"):
            self._session.headers.update(
                {
                    "User-Agent": self.user_agent,
                    "Accept": "application/json",
                }
            )

    @property
    def provider_name(self) -> str:
        return "YAHOO_FINANCE"

    @property
    def is_synthetic(self) -> bool:
        return False

    def get_supported_instruments(self) -> list[InstrumentMetadata]:
        """Return list of standard high-liquidity Indian instruments and benchmarks."""
        core_symbols = [
            ("RELIANCE", "Reliance Industries Limited", "Energy"),
            ("TCS", "Tata Consultancy Services Limited", "Information Technology"),
            ("INFY", "Infosys Limited", "Information Technology"),
            ("HDFCBANK", "HDFC Bank Limited", "Financial Services"),
            ("ICICIBANK", "ICICI Bank Limited", "Financial Services"),
            ("BHARTIARTL", "Bharti Airtel Limited", "Telecommunications"),
            ("SBIN", "State Bank of India", "Financial Services"),
            ("ITC", "ITC Limited", "Consumer Goods"),
            ("LT", "Larsen & Toubro Limited", "Construction"),
            ("HINDUNILVR", "Hindustan Unilever Limited", "Consumer Goods"),
            ("BAJFINANCE", "Bajaj Finance Limited", "Financial Services"),
            ("KOTAKBANK", "Kotak Mahindra Bank Limited", "Financial Services"),
        ]
        instruments = [
            InstrumentMetadata(
                symbol=sym,
                name=name,
                exchange=Exchange.NSE,
                sector=sec,
                is_active=True,
            )
            for sym, name, sec in core_symbols
        ]
        # Benchmark
        instruments.append(
            InstrumentMetadata(
                symbol="^NSEI",
                name="NIFTY 50 Index",
                exchange=Exchange.NSE,
                sector="Benchmark Index",
                is_active=True,
            )
        )
        return instruments

    def map_symbol_to_ticker(self, symbol: str) -> str:
        """Map canonical symbol to Yahoo Finance ticker representation.

        Examples:
            'TCS' -> 'TCS.NS'
            'RELIANCE' -> 'RELIANCE.NS'
            '^NSEI' -> '^NSEI' (benchmark index unchanged)
            'SBIN.NS' -> 'SBIN.NS'
        """
        clean = symbol.strip().upper()
        if clean.startswith("^") or clean.endswith(".NS") or clean.endswith(".BO"):
            return clean
        return f"{clean}.NS"

    def fetch_daily_bars(
        self,
        symbol: str,
        start_date: date,
        end_date: date,
    ) -> IngestionResult:
        """Fetch historical daily OHLCV bars and corporate actions from Yahoo Finance.

        Args:
            symbol: Ticker symbol (e.g. 'TCS', 'RELIANCE', or '^NSEI').
            start_date: Inclusive start date.
            end_date: Inclusive end date.

        Returns:
            IngestionResult containing canonical daily bars DataFrame and corporate action metadata.

        Raises:
            ProviderRateLimitError: If HTTP 429 rate limit is encountered.
            ProviderDataNotFoundError: If symbol does not exist or has no historical records.
            ProviderConnectionError: If network connection or HTTP timeout occurs.
        """
        clean_symbol = symbol.strip().upper()
        ticker = self.map_symbol_to_ticker(clean_symbol)

        # Convert date range to Unix timestamps (seconds since epoch in UTC)
        p1 = int(datetime.combine(start_date, time.min, tzinfo=UTC).timestamp())
        # End date covers through end of day
        p2 = int(datetime.combine(end_date, time.max, tzinfo=UTC).timestamp())

        url = f"{self.BASE_URL}/{ticker}"
        params = {
            "period1": p1,
            "period2": p2,
            "interval": "1d",
            "events": "div|split",
            "includeAdjustedClose": "true",
        }

        logger.info(
            f"Querying Yahoo Finance for {ticker} ({start_date} to {end_date}) [period1={p1}, period2={p2}]"
        )

        try:
            response = self._session.get(url, params=params, timeout=self.timeout)
        except (requests.exceptions.ConnectionError, requests.exceptions.Timeout) as exc:
            msg = f"Network connection error querying Yahoo Finance for '{ticker}': {exc}"
            logger.error(msg)
            raise ProviderConnectionError(msg) from exc
        except Exception as exc:
            msg = f"Unexpected HTTP client failure querying '{ticker}': {exc}"
            logger.error(msg)
            raise ProviderConnectionError(msg) from exc

        if response.status_code == 429:
            msg = f"Yahoo Finance API rate limit exceeded (HTTP 429) for '{ticker}'"
            logger.warning(msg)
            raise ProviderRateLimitError(msg)

        if response.status_code == 404:
            msg = f"Symbol '{ticker}' not found on Yahoo Finance (HTTP 404)"
            logger.warning(msg)
            raise ProviderDataNotFoundError(msg)

        if response.status_code != 200:
            msg = f"Yahoo Finance API returned unexpected HTTP {response.status_code} for '{ticker}': {response.text[:200]}"
            logger.error(msg)
            raise ProviderConnectionError(msg)

        try:
            payload = response.json()
        except Exception as exc:
            msg = f"Failed to parse JSON response from Yahoo Finance for '{ticker}': {exc}"
            logger.error(msg)
            raise ProviderConnectionError(msg) from exc

        chart = payload.get("chart", {})
        error = chart.get("error")
        if error:
            error_desc = error.get("description", str(error))
            msg = f"Yahoo Finance returned error for '{ticker}': {error_desc}"
            logger.warning(msg)
            raise ProviderDataNotFoundError(msg)

        results = chart.get("result")
        if not results or not isinstance(results, list):
            logger.info(f"Empty chart result for '{ticker}' between {start_date} and {end_date}")
            return self._build_empty_result(clean_symbol, start_date, end_date)

        raw_result = results[0]
        timestamps = raw_result.get("timestamp", [])
        if not timestamps:
            logger.info(f"No trading sessions returned for '{ticker}' in requested date range")
            return self._build_empty_result(clean_symbol, start_date, end_date)

        meta = raw_result.get("meta", {})
        indicators = raw_result.get("indicators", {})
        quote_list = indicators.get("quote", [{}])
        quote = quote_list[0] if quote_list else {}

        opens = quote.get("open", [])
        highs = quote.get("high", [])
        lows = quote.get("low", [])
        closes = quote.get("close", [])
        volumes = quote.get("volume", [])

        # Parse corporate actions from events payload
        events_payload = raw_result.get("events", {})
        corporate_actions = self._parse_corporate_actions(clean_symbol, events_payload)

        # Assemble canonical bars records
        records: list[dict[str, Any]] = []
        retrieved_at = datetime.now(UTC)

        for i, ts in enumerate(timestamps):
            o = opens[i] if i < len(opens) else None
            h = highs[i] if i < len(highs) else None
            l_val = lows[i] if i < len(lows) else None
            c = closes[i] if i < len(closes) else None
            v = volumes[i] if i < len(volumes) else None

            # Filter out non-trading sessions, null observations, or non-positive prices
            if (
                o is None
                or h is None
                or l_val is None
                or c is None
                or o <= 0
                or h <= 0
                or l_val <= 0
                or c <= 0
            ):
                continue

            # Check bar price invariants
            core_max = max(o, c)
            core_min = min(o, c)
            if h < core_max or l_val > core_min:
                logger.warning(
                    f"Skipping malformed OHLC bar for {clean_symbol} on session ts={ts}: "
                    f"open={o}, high={h}, low={l_val}, close={c}"
                )
                continue

            # Convert epoch timestamp to Indian Standard Time (IST) date
            bar_date = datetime.fromtimestamp(ts, tz=IST_TZ).date()

            # Filter to requested inclusive date window
            if bar_date < start_date or bar_date > end_date:
                continue

            vol_val = int(v) if (v is not None and v >= 0) else 0

            records.append(
                {
                    "symbol": clean_symbol,
                    "trade_date": bar_date,
                    "open": float(o),
                    "high": float(h),
                    "low": float(l_val),
                    "close": float(c),
                    "volume": vol_val,
                    "source": "YAHOO_FINANCE",
                    "retrieved_at": retrieved_at,
                    "turnover": None,
                    "vwap": None,
                }
            )

        df = pd.DataFrame(records)
        if df.empty:
            return self._build_empty_result(clean_symbol, start_date, end_date)

        # Ensure sorted chronologically and drop duplicate dates if any
        df["trade_date"] = pd.to_datetime(df["trade_date"]).dt.date
        df.drop_duplicates(subset=["symbol", "trade_date"], keep="last", inplace=True)
        df.sort_values(by="trade_date", inplace=True)
        df.reset_index(drop=True, inplace=True)

        return IngestionResult(
            provider="YAHOO_FINANCE",
            symbol=clean_symbol,
            start_date=start_date,
            end_date=end_date,
            retrieved_at=retrieved_at,
            status=IngestionStatus.SUCCESS,
            record_count=len(df),
            data=df,
            is_synthetic=False,
            metadata={
                "corporate_actions": corporate_actions,
                "exchange": meta.get("exchangeName"),
                "currency": meta.get("currency"),
                "raw_ticker": ticker,
                "timezone": meta.get("timezone", "IST"),
            },
        )

    def _parse_corporate_actions(
        self,
        symbol: str,
        events: dict[str, Any],
    ) -> list[CorporateActionEvent]:
        """Extract and structure corporate actions from Yahoo Finance chart events payload."""
        actions: list[CorporateActionEvent] = []

        # 1. Cash Dividends
        divs = events.get("dividends", {})
        if isinstance(divs, dict):
            for _, div_item in divs.items():
                try:
                    amount = float(div_item.get("amount", 0.0))
                    ts = div_item.get("date")
                    if amount > 0 and ts:
                        ex_date = datetime.fromtimestamp(ts, tz=IST_TZ).date()
                        actions.append(
                            CorporateActionEvent(
                                symbol=symbol,
                                ex_date=ex_date,
                                action_type=CorporateActionType.CASH_DIVIDEND,
                                dividend_amount=amount,
                                is_synthetic=False,
                                source="YAHOO_FINANCE",
                                notes=f"Real Cash Dividend of INR {amount:.2f} via Yahoo Finance",
                            )
                        )
                except Exception as exc:
                    logger.warning(f"Error parsing dividend item for {symbol}: {exc}")

        # 2. Stock Splits
        splits = events.get("splits", {})
        if isinstance(splits, dict):
            for _, split_item in splits.items():
                try:
                    num = float(split_item.get("numerator", 1.0))
                    den = float(split_item.get("denominator", 1.0))
                    ts = split_item.get("date")
                    if num > 0 and den > 0 and ts:
                        ex_date = datetime.fromtimestamp(ts, tz=IST_TZ).date()
                        actions.append(
                            CorporateActionEvent(
                                symbol=symbol,
                                ex_date=ex_date,
                                action_type=CorporateActionType.STOCK_SPLIT,
                                ratio_numerator=num,
                                ratio_denominator=den,
                                is_synthetic=False,
                                source="YAHOO_FINANCE",
                                notes=f"Real Stock Split ({num}:{den}) via Yahoo Finance",
                            )
                        )
                except Exception as exc:
                    logger.warning(f"Error parsing split item for {symbol}: {exc}")

        # Sort corporate actions chronologically by ex-date
        actions.sort(key=lambda a: a.ex_date)
        return actions

    def _build_empty_result(
        self,
        symbol: str,
        start_date: date,
        end_date: date,
    ) -> IngestionResult:
        """Construct empty IngestionResult when 0 trading observations exist."""
        return IngestionResult(
            provider="YAHOO_FINANCE",
            symbol=symbol,
            start_date=start_date,
            end_date=end_date,
            retrieved_at=datetime.now(UTC),
            status=IngestionStatus.EMPTY,
            record_count=0,
            data=pd.DataFrame(),
            is_synthetic=False,
            metadata={"corporate_actions": []},
        )
