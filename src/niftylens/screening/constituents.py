"""Point-in-time universe membership tracking and survivorship bias management."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from enum import StrEnum


class UniverseType(StrEnum):
    """Categorization of quantitative candidate universe selection."""

    POINT_IN_TIME_DYNAMIC = "POINT_IN_TIME_DYNAMIC"
    STATIC_FIXED_UNIVERSE = "STATIC_FIXED_UNIVERSE"


@dataclass(frozen=True)
class ConstituentMembershipRecord:
    """Historical index constituent tenure representation."""

    index_symbol: str
    symbol: str
    effective_from: date
    effective_to: date | None = None  # None indicates currently active
    inclusion_reason: str | None = None
    exclusion_reason: str | None = None

    def is_active_on(self, as_of_date: date) -> bool:
        """Evaluate whether instrument was an active constituent on as_of_date."""
        if as_of_date < self.effective_from:
            return False
        if self.effective_to is not None and as_of_date > self.effective_to:
            return False
        return True


class PointInTimeUniverseManager:
    """Manages index membership history and assesses survivorship bias status.

    Guarantees:
        - Never infers historical membership prior to an instrument's inclusion date.
        - Identifies delisted or expelled instruments if membership history is provided.
        - Surfaces prominent warnings when evaluating a static modern universe across history.
    """

    def __init__(
        self,
        records: Sequence[ConstituentMembershipRecord] | None = None,
    ) -> None:
        self._records: list[ConstituentMembershipRecord] = list(records or [])

    def add_membership_record(self, record: ConstituentMembershipRecord) -> None:
        """Register an effective-dated index constituent event."""
        self._records.append(record)

    def get_constituents(
        self,
        index_symbol: str,
        as_of_date: date,
    ) -> list[str]:
        """Return symbols that were active index constituents on as_of_date."""
        target_index = index_symbol.strip().upper()
        active = [
            r.symbol
            for r in self._records
            if r.index_symbol == target_index and r.is_active_on(as_of_date)
        ]
        return sorted(set(active))

    def has_historical_membership(self, index_symbol: str) -> bool:
        """Check whether historical reconstitution records exist for the specified index."""
        target_index = index_symbol.strip().upper()
        return any(r.index_symbol == target_index for r in self._records)

    @staticmethod
    def get_survivorship_bias_warning(universe_type: UniverseType) -> str:
        """Return standardized methodological warning for candidate universe selection."""
        if universe_type == UniverseType.STATIC_FIXED_UNIVERSE:
            return (
                "⚠️ SURVIVORSHIP BIAS WARNING: Backtest and screening are configured with a "
                "fixed modern constituent universe. Securities that were delisted, liquidated, "
                "or dropped from the index during historical periods are excluded, which can "
                "artificially inflate historical strategy returns."
            )
        return (
            "✅ POINT-IN-TIME UNIVERSE: Reconstituted strictly as of historical effective dates. "
            "Delisted and expelled instruments are accounted for."
        )
