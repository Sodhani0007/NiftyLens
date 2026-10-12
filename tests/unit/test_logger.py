"""Unit tests for structured logging and sensitive context sanitization."""

import logging

from niftylens.common.logger import SafeFormatter, sanitize_record, setup_logger


def test_sanitize_record_masks_secrets():
    """Verify sensitive keys are masked with asterisks."""
    data = {
        "user": "analyst",
        "password": "secret_password_123",
        "api_key": "live_key_xyz",
        "nested": {"token": "jwt_token_abc", "symbol": "TCS"},
    }
    sanitized = sanitize_record(data)

    assert sanitized["user"] == "analyst"
    assert sanitized["password"] == "******"
    assert sanitized["api_key"] == "******"
    assert sanitized["nested"]["token"] == "******"
    assert sanitized["nested"]["symbol"] == "TCS"


def test_safe_formatter_format():
    """Verify SafeFormatter formats log messages properly."""
    formatter = SafeFormatter()
    record = logging.LogRecord(
        name="test_logger",
        level=logging.INFO,
        pathname="test.py",
        lineno=10,
        msg="Ingestion finished successfully",
        args=(),
        exc_info=None,
    )
    record.extra = {"api_key": "secret_value", "symbol": "INFY"}  # type: ignore

    formatted = formatter.format(record)
    assert "[INFO   ] [test_logger] Ingestion finished successfully" in formatted
    assert "api_key" in formatted
    assert "secret_value" not in formatted
    assert "******" in formatted


def test_setup_logger_idempotent():
    """Verify setup_logger returns same logger instance and does not duplicate handlers."""
    logger1 = setup_logger("custom_test_logger")
    logger2 = setup_logger("custom_test_logger")
    assert logger1 is logger2
    assert len(logger1.handlers) == 1
