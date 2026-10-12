"""Corporate action models, validation rules, and backward price adjustment engine."""

from abc import ABC, abstractmethod
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date

import numpy as np
import pandas as pd

from niftylens.common.exceptions import CorporateActionError
from niftylens.common.types import CorporateActionType


@dataclass(frozen=True)
class CorporateActionEvent:
    """Represents a discrete, immutable corporate action event.

    CRITICAL ARCHITECTURAL CONVENTIONS:
    1. Unadjusted price observations must always be preserved as ground truth.
    2. Stock splits: A 2-for-1 split (numerator=2, denominator=1) doubles shares.
       Price adjustment factor = denominator / numerator = 0.5.
       Volume adjustment factor = numerator / denominator = 2.0.
    3. Bonus issues: A 1-for-1 bonus (numerator=1, denominator=1) awards 1 bonus share
       per 1 existing share, giving 2 shares total per 1 pre-event share.
       Effective share multiplier k = (denominator + numerator) / denominator = 2.0.
       Price adjustment factor = 1 / k = 0.5. Volume adjustment factor = k = 2.0.
    4. Cash dividends: Uses backward adjustment factor:
       factor = (previous eligible close - dividend per share) / previous eligible close.
       Applied only to sessions strictly prior to the ex-date.
    5. Point-in-time correctness: An action must only affect historical prices when
       evaluated as of an as_of_date >= ex_date.
    """

    symbol: str
    ex_date: date
    action_type: CorporateActionType
    event_id: str | None = None
    announcement_date: date | None = None
    record_date: date | None = None
    payment_date: date | None = None
    ratio_numerator: float | None = None
    ratio_denominator: float | None = None
    dividend_amount: float | None = None
    currency: str = "INR"
    source: str = "MANUAL"
    is_synthetic: bool = False
    is_valid: bool = True
    notes: str | None = None

    def __post_init__(self) -> None:
        """Validate corporate action parameters upon instantiation."""
        # Symbol validation
        if not self.symbol or not self.symbol.strip():
            raise CorporateActionError("Corporate action symbol cannot be empty")
        object.__setattr__(self, "symbol", self.symbol.strip().upper())

        # Normalize action_type to CorporateActionType enum if string passed
        if isinstance(self.action_type, str):
            try:
                object.__setattr__(
                    self, "action_type", CorporateActionType(self.action_type.upper())
                )
            except ValueError:
                # If not a standard enum value directly, check matching names
                try:
                    object.__setattr__(
                        self, "action_type", CorporateActionType[self.action_type.upper()]
                    )
                except KeyError:
                    pass

        # Generate stable event_id if not provided
        if not self.event_id or not self.event_id.strip():
            act_val = (
                self.action_type.value
                if hasattr(self.action_type, "value")
                else str(self.action_type)
            )
            auto_id = f"{self.symbol}_{act_val}_{self.ex_date.isoformat()}"
            object.__setattr__(self, "event_id", auto_id)

        # Date validations
        if self.announcement_date and self.announcement_date > self.ex_date:
            raise CorporateActionError(
                f"Announcement date ({self.announcement_date}) cannot be after ex-date ({self.ex_date})"
            )

        # Action-specific parameter validations
        if self.action_type in (
            CorporateActionType.STOCK_SPLIT,
            CorporateActionType.SPLIT,
        ):
            if (
                self.ratio_numerator is None
                or self.ratio_denominator is None
                or self.ratio_numerator <= 0
                or self.ratio_denominator <= 0
            ):
                raise CorporateActionError(
                    f"Stock split requires positive ratio numerator and denominator. "
                    f"Got numerator={self.ratio_numerator}, denominator={self.ratio_denominator}"
                )

        elif self.action_type in (
            CorporateActionType.BONUS_ISSUE,
            CorporateActionType.BONUS,
        ):
            if (
                self.ratio_numerator is None
                or self.ratio_denominator is None
                or self.ratio_numerator <= 0
                or self.ratio_denominator <= 0
            ):
                raise CorporateActionError(
                    f"Bonus issue requires positive ratio numerator and denominator. "
                    f"Got numerator={self.ratio_numerator}, denominator={self.ratio_denominator}"
                )

        elif self.action_type in (
            CorporateActionType.CASH_DIVIDEND,
            CorporateActionType.DIVIDEND,
        ):
            if self.dividend_amount is None or self.dividend_amount <= 0:
                raise CorporateActionError(
                    f"Cash dividend requires a strictly positive dividend_amount (> 0). Got {self.dividend_amount}"
                )
            if not self.currency or not self.currency.strip():
                raise CorporateActionError("Cash dividend currency cannot be empty")

    @property
    def effective_share_multiplier(self) -> float:
        """Calculate the post-event share multiplier k for price/volume scaling."""
        if self.action_type in (CorporateActionType.STOCK_SPLIT, CorporateActionType.SPLIT):
            assert self.ratio_numerator is not None and self.ratio_denominator is not None
            return float(self.ratio_numerator) / float(self.ratio_denominator)

        if self.action_type in (CorporateActionType.BONUS_ISSUE, CorporateActionType.BONUS):
            assert self.ratio_numerator is not None and self.ratio_denominator is not None
            # e.g., 1:1 bonus yields 1 + 1/1 = 2 shares total per 1 pre-event share
            return (float(self.ratio_denominator) + float(self.ratio_numerator)) / float(
                self.ratio_denominator
            )

        return 1.0


class BaseCorporateActionAdjuster(ABC):
    """Abstract interface for corporate action adjustment engines."""

    @abstractmethod
    def calculate_adjustment_factors(
        self,
        unadjusted_bars: pd.DataFrame,
        actions: Sequence[CorporateActionEvent],
        as_of_date: date | None = None,
    ) -> pd.DataFrame:
        """Calculate cumulative adjustment multipliers for a historical price series."""
        pass

    @abstractmethod
    def derive_adjusted_series(
        self,
        unadjusted_bars: pd.DataFrame,
        actions: Sequence[CorporateActionEvent],
        as_of_date: date | None = None,
    ) -> pd.DataFrame:
        """Derive split- and dividend-adjusted price series without modifying raw inputs."""
        pass


class CorporateActionAdjuster(BaseCorporateActionAdjuster):
    """Production-grade corporate action backward-adjustment calculation engine.

    Conventions:
        - Backward Adjustment: Historical observations strictly before the ex-date (trade_date < ex_date)
          are adjusted backward so that historical return calculations are continuous.
        - Point-in-Time Correctness: When as_of_date is provided, any corporate action with
          ex_date > as_of_date is excluded, preventing lookahead leakage.
        - Non-Mutation: The input unadjusted DataFrame is never modified.
    """

    def _validate_inputs(
        self,
        unadjusted_bars: pd.DataFrame,
        actions: Sequence[CorporateActionEvent],
    ) -> None:
        """Validate structural integrity of bars and action set."""
        if unadjusted_bars is None:
            raise CorporateActionError("Input unadjusted_bars cannot be None")

        if unadjusted_bars.empty:
            return

        # Required columns check
        req_cols = {"symbol", "trade_date", "open", "high", "low", "close", "volume"}
        missing = req_cols - set(unadjusted_bars.columns)
        if missing:
            raise CorporateActionError(f"Missing required columns in unadjusted_bars: {missing}")

        # Check single symbol invariant
        if unadjusted_bars["symbol"].nunique() > 1:
            symbols = unadjusted_bars["symbol"].unique().tolist()
            raise CorporateActionError(
                f"CorporateActionAdjuster operates on a single instrument series. Multiple symbols detected: {symbols}"
            )

        # Check for duplicate trade dates
        if unadjusted_bars["trade_date"].duplicated().any():
            dup_dates = unadjusted_bars[unadjusted_bars["trade_date"].duplicated()][
                "trade_date"
            ].tolist()
            raise CorporateActionError(
                f"Duplicate trade dates detected in unadjusted_bars: {dup_dates}. "
                "Observations must be strictly unique per symbol and date."
            )

        # Check for duplicate action IDs or conflicting events
        action_ids = [a.event_id for a in actions if a.event_id]
        if len(action_ids) != len(set(action_ids)):
            raise CorporateActionError("Duplicate corporate action event IDs detected in event set")

        # Check for duplicate action of same type on the exact same ex-date
        action_keys = [
            (
                a.symbol,
                a.action_type.value if hasattr(a.action_type, "value") else str(a.action_type),
                a.ex_date,
            )
            for a in actions
        ]
        if len(action_keys) != len(set(action_keys)):
            raise CorporateActionError(
                "Conflicting corporate actions detected with identical (symbol, action_type, ex_date)"
            )

    def calculate_adjustment_factors(
        self,
        unadjusted_bars: pd.DataFrame,
        actions: Sequence[CorporateActionEvent],
        as_of_date: date | None = None,
    ) -> pd.DataFrame:
        """Calculate chronological adjustment multipliers for each session date.

        Returns DataFrame containing:
            'trade_date', 'split_factor', 'dividend_factor', 'cumulative_factor', 'volume_factor'.
        """
        self._validate_inputs(unadjusted_bars, actions)

        if unadjusted_bars.empty:
            return pd.DataFrame(
                columns=[
                    "trade_date",
                    "split_factor",
                    "dividend_factor",
                    "cumulative_factor",
                    "volume_factor",
                ]
            )

        # Sort bars chronologically
        bars = unadjusted_bars.sort_values("trade_date").reset_index(drop=True)
        dates = bars["trade_date"].tolist()
        symbol = bars["symbol"].iloc[0]

        # Initialize factors to 1.0
        n = len(bars)
        split_factors = np.ones(n, dtype=float)
        dividend_factors = np.ones(n, dtype=float)
        volume_factors = np.ones(n, dtype=float)

        # Filter actions: only valid actions for this symbol, effective as of as_of_date
        eligible_actions = [
            a
            for a in actions
            if a.symbol == symbol and a.is_valid and (as_of_date is None or a.ex_date <= as_of_date)
        ]

        # Sort actions deterministically: chronologically by ex-date, then splits/bonuses before dividends, then event_id
        def _sort_key(act: CorporateActionEvent) -> tuple[date, int, str]:
            is_split = act.action_type in (
                CorporateActionType.STOCK_SPLIT,
                CorporateActionType.SPLIT,
                CorporateActionType.BONUS_ISSUE,
                CorporateActionType.BONUS,
            )
            return (act.ex_date, 0 if is_split else 1, act.event_id or "")

        sorted_actions = sorted(eligible_actions, key=_sort_key)

        for act in sorted_actions:
            ex_date = act.ex_date

            # Split / Bonus Issue adjustment
            if act.action_type in (
                CorporateActionType.STOCK_SPLIT,
                CorporateActionType.SPLIT,
                CorporateActionType.BONUS_ISSUE,
                CorporateActionType.BONUS,
            ):
                k = act.effective_share_multiplier
                price_adj = 1.0 / k
                vol_adj = k

                # Apply backward adjustment to all sessions strictly before ex-date
                mask = [d < ex_date for d in dates]
                split_factors[mask] *= price_adj
                volume_factors[mask] *= vol_adj

            # Cash Dividend adjustment
            elif act.action_type in (
                CorporateActionType.CASH_DIVIDEND,
                CorporateActionType.DIVIDEND,
            ):
                assert act.dividend_amount is not None

                # Find the previous eligible trading session's close strictly before ex_date
                prior_sessions = bars[bars["trade_date"] < ex_date]
                if prior_sessions.empty:
                    raise CorporateActionError(
                        f"Cannot compute cash dividend adjustment for {symbol} on {ex_date}: "
                        "No prior trading session exists before the ex-date."
                    )

                prev_close = float(prior_sessions["close"].iloc[-1])

                if prev_close <= 0:
                    raise CorporateActionError(
                        f"Invalid non-positive previous close ({prev_close}) on "
                        f"{prior_sessions['trade_date'].iloc[-1]} for dividend adjustment."
                    )

                if act.dividend_amount >= prev_close:
                    raise CorporateActionError(
                        f"Cash dividend per share ({act.dividend_amount}) is greater than or equal to "
                        f"the previous session close ({prev_close}) on {prior_sessions['trade_date'].iloc[-1]}."
                    )

                div_factor = (prev_close - act.dividend_amount) / prev_close

                # Apply backward adjustment to all sessions strictly before ex-date
                mask = [d < ex_date for d in dates]
                dividend_factors[mask] *= div_factor

        cumulative_factors = split_factors * dividend_factors

        return pd.DataFrame(
            {
                "trade_date": dates,
                "split_factor": np.round(split_factors, 8),
                "dividend_factor": np.round(dividend_factors, 8),
                "cumulative_factor": np.round(cumulative_factors, 8),
                "volume_factor": np.round(volume_factors, 8),
            }
        )

    def derive_adjusted_series(
        self,
        unadjusted_bars: pd.DataFrame,
        actions: Sequence[CorporateActionEvent],
        as_of_date: date | None = None,
    ) -> pd.DataFrame:
        """Derive split- and dividend-adjusted OHLCV price series.

        Guarantees:
            - The input DataFrame unadjusted_bars is NOT mutated.
            - Observations on or after an event's ex-date remain unadjusted for that event.
            - If as_of_date is provided, actions occurring after that date are excluded.
            - Raw prices, adjusted prices, and multiplier factors are distinguished.

        Returns:
            New DataFrame with columns:
                ['symbol', 'trade_date', 'open', 'high', 'low', 'close', 'volume',
                 'adj_open', 'adj_high', 'adj_low', 'adj_close', 'adj_volume',
                 'split_factor', 'dividend_factor', 'cumulative_factor']
        """
        self._validate_inputs(unadjusted_bars, actions)

        if unadjusted_bars.empty:
            cols = [
                "symbol",
                "trade_date",
                "open",
                "high",
                "low",
                "close",
                "volume",
                "adj_open",
                "adj_high",
                "adj_low",
                "adj_close",
                "adj_volume",
                "split_factor",
                "dividend_factor",
                "cumulative_factor",
            ]
            return pd.DataFrame(columns=cols)

        # Clone input to guarantee non-mutation
        bars = unadjusted_bars.copy().sort_values("trade_date").reset_index(drop=True)

        factors_df = self.calculate_adjustment_factors(bars, actions, as_of_date=as_of_date)

        cum_price_factors = factors_df["cumulative_factor"].values
        cum_vol_factors = factors_df["volume_factor"].values

        bars["adj_open"] = np.round(bars["open"].values * cum_price_factors, 4)
        bars["adj_high"] = np.round(bars["high"].values * cum_price_factors, 4)
        bars["adj_low"] = np.round(bars["low"].values * cum_price_factors, 4)
        bars["adj_close"] = np.round(bars["close"].values * cum_price_factors, 4)
        bars["adj_volume"] = np.round(bars["volume"].values * cum_vol_factors).astype(int)

        bars["split_factor"] = factors_df["split_factor"].values
        bars["dividend_factor"] = factors_df["dividend_factor"].values
        bars["cumulative_factor"] = factors_df["cumulative_factor"].values

        return bars
