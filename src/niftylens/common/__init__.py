"""Shared types, configuration, exceptions, and logging."""

from niftylens.common.exceptions import (
    ConfigurationError,
    CorporateActionError,
    DatabaseConnectionError,
    DataQualityError,
    IngestionError,
    NiftyLensError,
    ProviderConnectionError,
    ProviderDataNotFoundError,
    ProviderNotFoundError,
    ProviderRateLimitError,
)
from niftylens.common.logger import logger, setup_logger
from niftylens.common.types import (
    CanonicalBarRecord,
    CorporateActionType,
    Exchange,
    IngestionResult,
    IngestionStatus,
    InstrumentMetadata,
)

__all__ = [
    "NiftyLensError",
    "ConfigurationError",
    "IngestionError",
    "ProviderNotFoundError",
    "ProviderConnectionError",
    "ProviderRateLimitError",
    "ProviderDataNotFoundError",
    "DataQualityError",
    "DatabaseConnectionError",
    "CorporateActionError",
    "logger",
    "setup_logger",
    "IngestionStatus",
    "Exchange",
    "CorporateActionType",
    "InstrumentMetadata",
    "CanonicalBarRecord",
    "IngestionResult",
]
