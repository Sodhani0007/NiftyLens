"""Abstract base interface for all market data source adapters."""

from abc import ABC, abstractmethod
from datetime import date

from niftylens.common.types import IngestionResult, InstrumentMetadata


class BaseDataSourceAdapter(ABC):
    """Abstract interface defining the contract for market data providers.

    All implementations (synthetic, archival, licensed broker APIs) must
    conform to this contract to decouple downstream analytical pipelines
    from upstream provider idiosyncrasies.
    """

    @property
    @abstractmethod
    def provider_name(self) -> str:
        """Unique identifier name of the data provider."""
        pass

    @property
    def is_synthetic(self) -> bool:
        """Flag indicating whether the data returned is synthetic."""
        return False

    @abstractmethod
    def get_supported_instruments(self) -> list[InstrumentMetadata]:
        """Fetch list of supported instruments and their static attributes."""
        pass

    @abstractmethod
    def fetch_daily_bars(
        self,
        symbol: str,
        start_date: date,
        end_date: date,
    ) -> IngestionResult:
        """Fetch historical daily OHLCV bars over an inclusive date range.

        Args:
            symbol: Ticker symbol (e.g. 'TCS', 'RELIANCE').
            start_date: Inclusive start date.
            end_date: Inclusive end date.

        Returns:
            IngestionResult containing the normalized DataFrame and audit metadata.

        Raises:
            IngestionError: If network, protocol, or unexpected adapter failure occurs.
        """
        pass
