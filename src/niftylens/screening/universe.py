"""Universe representation and historical market data container for screening."""

from collections.abc import Sequence

import pandas as pd

from niftylens.screening.models import CandidateData


class InstrumentUniverse:
    """Manages an explicit collection of screening candidate instruments and their bar series.

    Guarantees:
        - Rejects duplicate symbol registration to prevent ambiguous data collisions.
        - Preserves chronological bar series for each candidate.
        - Does not infer or fabricate historical membership.
    """

    def __init__(self, candidates: Sequence[CandidateData] | None = None) -> None:
        self._candidates: dict[str, CandidateData] = {}
        if candidates:
            for c in candidates:
                self.add_candidate(c)

    @classmethod
    def from_dataframe_dict(
        cls,
        data_dict: dict[str, pd.DataFrame],
        price_basis: str = "adj_close",
    ) -> "InstrumentUniverse":
        """Convenience constructor from a mapping of symbol to OHLCV DataFrame."""
        universe = cls()
        for symbol, df in data_dict.items():
            universe.add_bars(symbol, df, price_basis=price_basis)
        return universe

    def add_candidate(self, candidate: CandidateData) -> None:
        """Register a new candidate in the screening universe.

        Raises:
            ValueError: If symbol is already registered or candidate data is invalid.
        """
        symbol = candidate.symbol.upper()
        if symbol in self._candidates:
            raise ValueError(f"Duplicate symbol '{symbol}' cannot be added to InstrumentUniverse.")
        self._candidates[symbol] = candidate

    def add_bars(
        self,
        symbol: str,
        bars: pd.DataFrame,
        price_basis: str = "adj_close",
        sector: str | None = None,
        industry: str | None = None,
    ) -> None:
        """Helper to create and register CandidateData directly from a bars DataFrame."""
        candidate = CandidateData(
            symbol=symbol,
            bars=bars,
            price_basis=price_basis,
            sector=sector,
            industry=industry,
        )
        self.add_candidate(candidate)

    def get_candidate(self, symbol: str) -> CandidateData | None:
        """Retrieve candidate data by symbol."""
        return self._candidates.get(symbol.strip().upper())

    @property
    def symbols(self) -> list[str]:
        """Return sorted list of all registered symbols."""
        return sorted(self._candidates.keys())

    @property
    def candidates(self) -> list[CandidateData]:
        """Return list of all registered CandidateData objects."""
        return [self._candidates[s] for s in self.symbols]

    def __len__(self) -> int:
        return len(self._candidates)

    def __contains__(self, symbol: str) -> bool:
        return symbol.strip().upper() in self._candidates
