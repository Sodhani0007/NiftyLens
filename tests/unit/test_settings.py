"""Unit tests for configuration settings and validation."""

from pathlib import Path

import pytest
from pydantic import ValidationError

from config.settings import Settings, get_settings


def test_default_settings():
    """Verify default settings values are safe and expected."""
    settings = Settings()
    assert settings.app_env in ["development", "testing", "production"]
    assert settings.database_url.startswith("sqlite")
    assert settings.default_data_provider == "SYNTHETIC"
    assert settings.log_level in ["DEBUG", "INFO", "WARNING", "ERROR"]
    assert isinstance(settings.data_dir, Path)


def test_invalid_database_scheme():
    """Verify ValueError is raised when an unsupported database dialect is supplied."""
    with pytest.raises(ValidationError) as exc_info:
        Settings(database_url="mysql://user:pass@localhost/db")
    assert "Unsupported database URL scheme" in str(exc_info.value)


def test_invalid_environment():
    """Verify ValidationError is raised when an invalid environment is specified."""
    with pytest.raises(ValidationError):
        Settings(app_env="staging_unsupported")  # type: ignore


def test_directory_creation_helper(tmp_path: Path):
    """Verify ensure_directories creates raw and fixture subdirectories."""
    custom_data_dir = tmp_path / "custom_data"
    settings = Settings(data_dir=custom_data_dir)
    settings.ensure_directories()

    assert (custom_data_dir / "raw").exists()
    assert (custom_data_dir / "fixtures").exists()


def test_get_settings_caching():
    """Verify get_settings returns a singleton cached instance."""
    s1 = get_settings()
    s2 = get_settings()
    assert s1 is s2
