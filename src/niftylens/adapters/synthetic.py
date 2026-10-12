"""Deterministic synthetic market data adapter for testing and offline development."""

from datetime import UTC, date, datetime, timedelta

import numpy as np
import pandas as pd

from niftylens.adapters.base import BaseDataSourceAdapter
from niftylens.common.exceptions import IngestionError
from niftylens.common.types import (
    Exchange,
    IngestionResult,
    IngestionStatus,
    InstrumentMetadata,
)


class SyntheticAdapter(BaseDataSourceAdapter):
    """Deterministic synthetic market data provider for unit testing and offline development.

    WARNING: Synthetic data is generated algorithmically for testing data pipelines
    and quantitative logic. It must NEVER be treated as real market observations.
    """

    SUPPORTED_INSTRUMENTS = [
        InstrumentMetadata(
            symbol="RELIANCE",
            name="Reliance Industries Ltd",
            exchange=Exchange.NSE,
            sector="Energy",
            industry="Oil & Gas",
        ),
        InstrumentMetadata(
            symbol="TCS",
            name="Tata Consultancy Services Ltd",
            exchange=Exchange.NSE,
            sector="Information Technology",
            industry="IT Services",
        ),
        InstrumentMetadata(
            symbol="INFY",
            name="Infosys Ltd",
            exchange=Exchange.NSE,
            sector="Information Technology",
            industry="IT Services",
        ),
        InstrumentMetadata(
            symbol="HDFCBANK",
            name="HDFC Bank Ltd",
            exchange=Exchange.NSE,
            sector="Financial Services",
            industry="Private Banks",
        ),
        InstrumentMetadata(
            symbol="ICICIBANK",
            name="ICICI Bank Ltd",
            exchange=Exchange.NSE,
            sector="Financial Services",
            industry="Private Banks",
        ),
    ]

    BASE_PRICES = {
        "RELIANCE": 2500.0,
        "TCS": 3800.0,
        "INFY": 1500.0,
        "HDFCBANK": 1600.0,
        "ICICIBANK": 1050.0,
    }

    def __init__(self, seed: int = 42) -> None:
        """Initialize synthetic adapter with a fixed default random seed."""
        self._default_seed = seed

    @property
    def provider_name(self) -> str:
        return "SYNTHETIC"

    @property
    def is_synthetic(self) -> bool:
        return True

    def get_supported_instruments(self) -> list[InstrumentMetadata]:
        return list(self.SUPPORTED_INSTRUMENTS)

    def fetch_daily_bars(
        self,
        symbol: str,
        start_date: date,
        end_date: date,
        seed: int | None = None,
        retrieved_at: datetime | None = None,
    ) -> IngestionResult:
        """Generate deterministic daily OHLCV bars for the given symbol and date range."""
        ts = retrieved_at or datetime.now(UTC)
        sym = symbol.upper()

        if start_date > end_date:
            raise IngestionError(
                f"Invalid date range: start_date ({start_date}) cannot be after end_date ({end_date})"
            )

        # Generate list of business days (Mon=0 to Fri=4)
        current = start_date
        business_days: list[date] = []
        while current <= end_date:
            if current.weekday() < 5:  # Monday to Friday
                business_days.append(current)
            current += timedelta(days=1)

        if not business_days:
            empty_df = pd.DataFrame(
                columns=[
                    "symbol",
                    "trade_date",
                    "open",
                    "high",
                    "low",
                    "close",
                    "volume",
                    "source",
                    "retrieved_at",
                    "turnover",
                    "vwap",
                ]
            )
            return IngestionResult(
                provider=self.provider_name,
                symbol=sym,
                start_date=start_date,
                end_date=end_date,
                retrieved_at=ts,
                status=IngestionStatus.EMPTY,
                record_count=0,
                data=empty_df,
                is_synthetic=True,
            )

        # Derive a deterministic integer seed from base seed, symbol string, and start date
        active_seed = (
            seed
            if seed is not None
            else (self._default_seed + sum(ord(c) for c in sym) + start_date.toordinal())
            % (2**31 - 1)
        )
        rng = np.random.default_rng(active_seed)

        base_price = self.BASE_PRICES.get(sym, 1000.0)
        n_days = len(business_days)

        # Generate geometric random returns (annualized ~18% vol, 10% drift)
        daily_drift = 0.10 / 252.0
        daily_vol = 0.18 / np.sqrt(252.0)
        returns = rng.normal(daily_drift, daily_vol, n_days)

        # Close price series
        price_multipliers = np.cumprod(1.0 + returns)
        close_prices = np.round(base_price * price_multipliers, 2)

        records = []
        for i, trade_date in enumerate(business_days):
            close = float(close_prices[i])
            # Open fluctuates within +/- 1.2% of close
            open_fluct = rng.uniform(-0.012, 0.012)
            open_price = round(max(close * (1.0 + open_fluct), 1.0), 2)

            # High and Low strictly bound open and close
            core_max = max(open_price, close)
            core_min = min(open_price, close)

            high_wick = rng.uniform(0.001, 0.018) * core_max
            low_wick = rng.uniform(0.001, 0.018) * core_min

            high_price = round(core_max + high_wick, 2)
            low_price = round(max(core_min - low_wick, 0.5), 2)

            # Volume and turnover
            volume = int(rng.integers(100_000, 2_500_000))
            vwap = round(core_min + (core_max - core_min) * rng.uniform(0.3, 0.7), 2)
            turnover = round(volume * vwap, 2)

            records.append(
                {
                    "symbol": sym,
                    "trade_date": trade_date,
                    "open": open_price,
                    "high": high_price,
                    "low": low_price,
                    "close": close,
                    "volume": volume,
                    "source": "SYNTHETIC",
                    "retrieved_at": ts,
                    "turnover": turnover,
                    "vwap": vwap,
                }
            )

        df = pd.DataFrame(records)

        return IngestionResult(
            provider=self.provider_name,
            symbol=sym,
            start_date=start_date,
            end_date=end_date,
            retrieved_at=ts,
            status=IngestionStatus.SUCCESS,
            record_count=len(df),
            data=df,
            is_synthetic=True,
            metadata={"seed_used": active_seed, "is_fixture": True},
        )
