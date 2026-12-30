"""Configuration rules (specification sections 2, 12, 13 and 15)."""

from __future__ import annotations

import pytest

from app.config import Config, ConfigError, normalise_database_url

LOCAL_DB = "postgresql+psycopg://astra:astra@localhost:5432/astra_tasks_test"


class TestDatabaseUrlNormalisation:
    """Section 15: convert to psycopg 3 and keep SSL settings."""

    def test_postgres_scheme_gets_the_psycopg_driver(self):
        assert normalise_database_url("postgres://u:p@host:5432/db") == (
            "postgresql+psycopg://u:p@host:5432/db"
        )

    def test_postgresql_scheme_gets_the_psycopg_driver(self):
        assert normalise_database_url("postgresql://u:p@host:5432/db") == (
            "postgresql+psycopg://u:p@host:5432/db"
        )

    def test_ssl_settings_survive_the_conversion(self):
        converted = normalise_database_url(
            "postgres://u:p@host:25060/db?sslmode=require&connect_timeout=10"
        )
        assert converted.startswith("postgresql+psycopg://")
        assert "sslmode=require" in converted
        assert "connect_timeout=10" in converted

    def test_a_password_with_punctuation_is_untouched(self):
        url = "postgres://u:p%40ss%3Aword@host:5432/db"
        assert normalise_database_url(url) == ("postgresql+psycopg://u:p%40ss%3Aword@host:5432/db")

    def test_an_explicit_driver_is_left_alone(self):
        url = "postgresql+asyncpg://u:p@host/db"
        assert normalise_database_url(url) == url

    def test_an_empty_url_is_returned_unchanged(self):
        assert normalise_database_url("") == ""


def production_env(monkeypatch) -> None:
    """Everything a production start needs, so a test can take one away."""
    monkeypatch.setenv("SECRET_KEY", "x" * 32)
    monkeypatch.setenv("DATABASE_URL", LOCAL_DB)
    monkeypatch.setenv("APP_BASE_URL", "https://example.test")
    monkeypatch.setenv("STORAGE_BACKEND", "spaces")
    monkeypatch.setenv("SPACES_REGION", "fra1")
    monkeypatch.setenv("SPACES_ENDPOINT", "https://fra1.digitaloceanspaces.com")
    monkeypatch.setenv("SPACES_BUCKET", "astra-tasks")
    monkeypatch.setenv("SPACES_KEY", "key")
    monkeypatch.setenv("SPACES_SECRET", "secret")


class TestProductionKeepsFilesInSpaces:
    """Section 11: App Platform erases the disk on every deployment, so
    files MUST go to Spaces in production. "local" is the default, so a
    missing variable would otherwise lose every upload at the next deploy
    without anything saying so."""

    def test_local_storage_in_production_refuses_to_start(self, monkeypatch):
        production_env(monkeypatch)
        monkeypatch.setenv("STORAGE_BACKEND", "local")
        with pytest.raises(ConfigError) as exc:
            Config({"APP_ENV": "production"})
        assert "spaces" in str(exc.value)

    def test_spaces_in_production_starts(self, monkeypatch):
        production_env(monkeypatch)
        assert Config({"APP_ENV": "production"}).STORAGE_BACKEND == "spaces"

    def test_local_storage_is_fine_anywhere_else(self, monkeypatch):
        monkeypatch.setenv("STORAGE_BACKEND", "local")
        config = Config({"APP_ENV": "development", "DATABASE_URL": LOCAL_DB})
        assert config.STORAGE_BACKEND == "local"


class TestRequiredVariables:
    """Section 13: in production, refuse to start when one is missing."""

    def test_production_without_a_secret_key_refuses_to_start(self, monkeypatch):
        monkeypatch.delenv("SECRET_KEY", raising=False)
        monkeypatch.setenv("DATABASE_URL", LOCAL_DB)
        monkeypatch.setenv("APP_BASE_URL", "https://example.test")
        monkeypatch.setenv("STORAGE_BACKEND", "local")
        with pytest.raises(ConfigError) as exc:
            Config({"APP_ENV": "production"})
        assert "SECRET_KEY" in str(exc.value)

    def test_production_without_a_database_url_refuses_to_start(self, monkeypatch):
        monkeypatch.setenv("SECRET_KEY", "x" * 32)
        monkeypatch.delenv("DATABASE_URL", raising=False)
        monkeypatch.setenv("APP_BASE_URL", "https://example.test")
        monkeypatch.setenv("STORAGE_BACKEND", "local")
        with pytest.raises(ConfigError) as exc:
            Config({"APP_ENV": "production"})
        assert "DATABASE_URL" in str(exc.value)

    def test_spaces_storage_requires_its_own_variables(self, monkeypatch):
        monkeypatch.setenv("SECRET_KEY", "x" * 32)
        monkeypatch.setenv("DATABASE_URL", LOCAL_DB)
        monkeypatch.setenv("APP_BASE_URL", "https://example.test")
        monkeypatch.setenv("STORAGE_BACKEND", "spaces")
        for name in (
            "SPACES_REGION",
            "SPACES_ENDPOINT",
            "SPACES_BUCKET",
            "SPACES_KEY",
            "SPACES_SECRET",
        ):
            monkeypatch.delenv(name, raising=False)
        with pytest.raises(ConfigError) as exc:
            Config({"APP_ENV": "production"})
        assert "SPACES_BUCKET" in str(exc.value)

    def test_development_supplies_a_fallback_secret_key(self, monkeypatch):
        monkeypatch.delenv("SECRET_KEY", raising=False)
        config = Config({"APP_ENV": "development", "DATABASE_URL": LOCAL_DB})
        assert config.SECRET_KEY


class TestDatabaseChoice:
    """Section 2: the locking rules depend on PostgreSQL."""

    def test_sqlite_is_refused(self):
        with pytest.raises(ConfigError) as exc:
            Config({"APP_ENV": "development", "DATABASE_URL": "sqlite:///astra.db"})
        assert "PostgreSQL" in str(exc.value)


class TestOtherSettings:
    def test_an_unknown_storage_backend_is_refused(self):
        with pytest.raises(ConfigError):
            Config(
                {
                    "APP_ENV": "development",
                    "DATABASE_URL": LOCAL_DB,
                    "STORAGE_BACKEND": "dropbox",
                }
            )

    def test_off_shift_limit_defaults_to_four_hours(self, monkeypatch):
        """Assumption A6."""
        monkeypatch.delenv("OFF_SHIFT_LIMIT_HOURS", raising=False)
        config = Config({"APP_ENV": "development", "DATABASE_URL": LOCAL_DB})
        assert config.OFF_SHIFT_LIMIT_HOURS == 4

    def test_off_shift_limit_is_read_from_the_environment(self, monkeypatch):
        monkeypatch.setenv("OFF_SHIFT_LIMIT_HOURS", "6")
        config = Config({"APP_ENV": "development", "DATABASE_URL": LOCAL_DB})
        assert config.OFF_SHIFT_LIMIT_HOURS == 6

    def test_a_non_numeric_off_shift_limit_is_refused(self, monkeypatch):
        monkeypatch.setenv("OFF_SHIFT_LIMIT_HOURS", "soon")
        with pytest.raises(ConfigError):
            Config({"APP_ENV": "development", "DATABASE_URL": LOCAL_DB})

    def test_session_cookies_follow_section_12(self, monkeypatch):
        production_env(monkeypatch)
        config = Config({"APP_ENV": "production"})
        assert config.SESSION_COOKIE_SECURE is True
        assert config.SESSION_COOKIE_HTTPONLY is True
        assert config.SESSION_COOKIE_SAMESITE == "Lax"
        assert config.PERMANENT_SESSION_LIFETIME == 14 * 24 * 60 * 60

    def test_the_connection_pool_is_small(self):
        """Section 15: every process must fit the database's connection limit."""
        config = Config({"APP_ENV": "development", "DATABASE_URL": LOCAL_DB})
        assert config.SQLALCHEMY_ENGINE_OPTIONS["pool_size"] == 5
        assert config.SQLALCHEMY_ENGINE_OPTIONS["max_overflow"] == 5
        assert config.SQLALCHEMY_ENGINE_OPTIONS["pool_pre_ping"] is True
