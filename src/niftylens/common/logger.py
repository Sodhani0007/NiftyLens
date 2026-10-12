"""Structured logging module for NiftyLens."""

import logging
import sys
from typing import Any

# Sensitive keys that must never be emitted into logs
SENSITIVE_KEYS = {
    "password",
    "secret",
    "token",
    "api_key",
    "credentials",
    "authorization",
    "private_key",
    "access_token",
    "refresh_token",
    "auth",
}


def sanitize_record(record_data: dict[str, Any]) -> dict[str, Any]:
    """Sanitize sensitive keys from log and snapshot metadata recursively."""
    sanitized: dict[str, Any] = {}
    for key, value in record_data.items():
        if isinstance(value, dict):
            sanitized[key] = sanitize_record(value)
        elif isinstance(value, list):
            sanitized[key] = [
                sanitize_record(item) if isinstance(item, dict) else item for item in value
            ]
        elif any(sensitive in str(key).lower() for sensitive in SENSITIVE_KEYS):
            sanitized[key] = "******"
        else:
            sanitized[key] = value
    return sanitized


class SafeFormatter(logging.Formatter):
    """Custom formatter with ISO timestamps and safe record formatting."""

    def format(self, record: logging.LogRecord) -> str:
        # Standard formatted output
        timestamp = self.formatTime(record, "%Y-%m-%d %H:%M:%S")
        level = record.levelname
        name = record.name
        message = record.getMessage()

        # Append extra contextual attributes if present
        extras = getattr(record, "extra", None)
        extra_str = ""
        if isinstance(extras, dict):
            clean_extras = sanitize_record(extras)
            extra_str = f" | context={clean_extras}"

        return f"[{timestamp}] [{level:<7}] [{name}] {message}{extra_str}"


def setup_logger(name: str = "niftylens", level: str = "INFO") -> logging.Logger:
    """Configure and return an application logger."""
    logger = logging.getLogger(name)

    # Avoid duplicate handlers if logger was already initialized
    if not logger.handlers:
        logger.setLevel(getattr(logging, level.upper(), logging.INFO))

        handler = logging.StreamHandler(sys.stdout)
        handler.setFormatter(SafeFormatter())
        logger.addHandler(handler)

        # Do not propagate to root logger to avoid double logging
        logger.propagate = False

    return logger


# Default logger instance
logger = setup_logger()
