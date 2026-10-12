"""Custom exception hierarchy for NiftyLens."""


class NiftyLensError(Exception):
    """Base exception for all domain and platform errors in NiftyLens."""

    def __init__(self, message: str, details: dict | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.details = details or {}


class ConfigurationError(NiftyLensError):
    """Raised when environment or application configuration is invalid or missing."""


class IngestionError(NiftyLensError):
    """Raised when data ingestion from a provider fails or yields invalid payloads."""


class ProviderNotFoundError(IngestionError):
    """Raised when a requested market data provider adapter is unregistered."""


class ProviderConnectionError(IngestionError):
    """Raised when network connection or timeout occurs during provider call."""


class ProviderRateLimitError(IngestionError):
    """Raised when provider throttles or rate limits requests."""


class ProviderDataNotFoundError(IngestionError):
    """Raised when requested instrument or date range is not found."""


class DataQualityError(NiftyLensError):
    """Raised when data violates integrity contracts, validation rules, or bar invariants."""


class DatabaseConnectionError(NiftyLensError):
    """Raised when database engine creation or connection verification fails."""


class CorporateActionError(NiftyLensError):
    """Raised when corporate action calculation or alignment encounters anomalies."""
