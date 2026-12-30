"""Application configuration.

Environment variables are read once, here, so every process (web, worker,
migrate job, tests) treats them identically. In production the app refuses to
start when a required variable is missing (spec section 13).
"""

from __future__ import annotations

import os
from urllib.parse import urlsplit, urlunsplit

#: Variables that must be present when APP_ENV is "production".
REQUIRED_IN_PRODUCTION = (
    "SECRET_KEY",
    "DATABASE_URL",
    "APP_BASE_URL",
    "STORAGE_BACKEND",
)

#: Extra variables required when STORAGE_BACKEND is "spaces".
REQUIRED_FOR_SPACES = (
    "SPACES_REGION",
    "SPACES_ENDPOINT",
    "SPACES_BUCKET",
    "SPACES_KEY",
    "SPACES_SECRET",
)


class ConfigError(RuntimeError):
    """Raised when configuration is missing or unusable."""


def normalise_database_url(url: str) -> str:
    """Return *url* using the psycopg 3 driver, preserving everything else.

    App Platform and most managed providers hand out ``postgres://`` or
    ``postgresql://`` addresses. SQLAlchemy 2 needs an explicit driver, and the
    spec (section 15) requires psycopg 3. Query parameters carry SSL settings
    such as ``sslmode=require``, so the URL is rebuilt rather than rewritten by
    string replacement.
    """
    if not url:
        return url

    parts = urlsplit(url)
    scheme = parts.scheme.lower()

    if scheme in ("postgres", "postgresql"):
        scheme = "postgresql+psycopg"
    elif scheme.startswith("postgresql+"):
        # Already carries a driver. Leave it alone so a deliberate choice of
        # driver in an environment variable is honoured.
        return url
    else:
        return url

    return urlunsplit((scheme, parts.netloc, parts.path, parts.query, parts.fragment))


def _env_bool(name: str, default: bool) -> bool:
    raw = os.environ.get(name)
    if raw is None or raw == "":
        return default
    return raw.strip().lower() in ("1", "true", "yes", "on")


def _env_int(name: str, default: int) -> int:
    raw = os.environ.get(name)
    if raw is None or raw.strip() == "":
        return default
    try:
        return int(raw)
    except ValueError as exc:
        raise ConfigError(f"{name} must be a whole number, got {raw!r}") from exc


class Config:
    """Configuration built from the environment.

    Instantiated by :func:`app.create_app`. Reading happens at instantiation so
    tests can set variables and build a fresh config without reimporting.
    """

    def __init__(self, overrides: dict | None = None) -> None:
        overrides = overrides or {}

        self.APP_ENV = overrides.get("APP_ENV") or os.environ.get("APP_ENV", "development")
        self.TESTING = bool(overrides.get("TESTING", False))
        self.DEBUG = bool(overrides.get("DEBUG", False))

        self.is_production = self.APP_ENV == "production"

        self.SECRET_KEY = overrides.get("SECRET_KEY") or os.environ.get("SECRET_KEY") or ""

        database_url = overrides.get("DATABASE_URL") or os.environ.get("DATABASE_URL") or ""
        self.SQLALCHEMY_DATABASE_URI = normalise_database_url(database_url)

        self.APP_BASE_URL = (
            overrides.get("APP_BASE_URL")
            or os.environ.get("APP_BASE_URL")
            or "http://localhost:5000"
        ).rstrip("/")

        self.STORAGE_BACKEND = (
            overrides.get("STORAGE_BACKEND") or os.environ.get("STORAGE_BACKEND") or "local"
        )
        # Overrides as well as the environment, like everything else here,
        # so a test can build a production configuration without reaching
        # for the process environment.
        for name in REQUIRED_FOR_SPACES:
            setattr(self, name, overrides.get(name) or os.environ.get(name, ""))
        self.LOCAL_STORAGE_DIR = overrides.get("LOCAL_STORAGE_DIR") or os.environ.get(
            "LOCAL_STORAGE_DIR", "var/uploads"
        )

        # Section 4.6 / assumption A6.
        self.OFF_SHIFT_LIMIT_HOURS = _env_int("OFF_SHIFT_LIMIT_HOURS", 4)

        # Section 15: keep the pool small so web, worker and job processes all
        # fit inside the managed database's connection limit.
        self.SQLALCHEMY_ENGINE_OPTIONS = {
            "pool_size": 5,
            "max_overflow": 5,
            "pool_pre_ping": True,
            "pool_recycle": 1800,
        }
        self.SQLALCHEMY_TRACK_MODIFICATIONS = False

        # Section 12: cookies and sessions.
        self.SESSION_COOKIE_HTTPONLY = True
        self.SESSION_COOKIE_SAMESITE = "Lax"
        self.SESSION_COOKIE_SECURE = _env_bool("SESSION_COOKIE_SECURE", self.is_production)
        self.SESSION_COOKIE_NAME = "astra_session"
        self.REMEMBER_COOKIE_HTTPONLY = True
        self.REMEMBER_COOKIE_SAMESITE = "Lax"
        self.REMEMBER_COOKIE_SECURE = self.SESSION_COOKIE_SECURE
        self.PERMANENT_SESSION_LIFETIME = 14 * 24 * 60 * 60  # 14 days
        self.REMEMBER_COOKIE_DURATION = self.PERMANENT_SESSION_LIFETIME
        self.WTF_CSRF_TIME_LIMIT = None

        # Section 11, assumption A11.
        self.MAX_ATTACHMENT_BYTES = 25 * 1024 * 1024
        self.MAX_ATTACHMENTS_PER_TASK = 20
        # Leave headroom over the per-file limit for form overhead.
        self.MAX_CONTENT_LENGTH = self.MAX_ATTACHMENT_BYTES + (1024 * 1024)

        # Section 15: number of proxies actually in front of the app.
        self.TRUSTED_PROXY_COUNT = _env_int("TRUSTED_PROXY_COUNT", 1 if self.is_production else 0)

        # Section 10.
        self.WORKER_INTERVAL_SECONDS = _env_int("WORKER_INTERVAL_SECONDS", 30)
        self.WORKER_BATCH_SIZE = _env_int("WORKER_BATCH_SIZE", 50)
        self.SHIFT_END_REMINDER_MINUTES = _env_int("SHIFT_END_REMINDER_MINUTES", 15)

        for key, value in overrides.items():
            setattr(self, key, value)

        self.validate()

    def validate(self) -> None:
        """Fail loudly rather than start half-configured."""
        if self.is_production:
            missing = [
                name
                for name in REQUIRED_IN_PRODUCTION
                if not (os.environ.get(name) or getattr(self, name, "") or "")
            ]
            if not self.SQLALCHEMY_DATABASE_URI and "DATABASE_URL" not in missing:
                missing.append("DATABASE_URL")
            if self.STORAGE_BACKEND == "spaces":
                missing += [name for name in REQUIRED_FOR_SPACES if not getattr(self, name, "")]
            if missing:
                raise ConfigError(
                    "Missing required environment variables in production: "
                    + ", ".join(sorted(set(missing)))
                )

        if not self.SQLALCHEMY_DATABASE_URI:
            raise ConfigError("DATABASE_URL is required.")

        if "sqlite" in self.SQLALCHEMY_DATABASE_URI:
            # Section 2: the locking rules depend on PostgreSQL.
            raise ConfigError("Astra Tasks requires PostgreSQL. SQLite is not supported.")

        if self.STORAGE_BACKEND not in ("local", "spaces"):
            raise ConfigError(
                f"STORAGE_BACKEND must be 'local' or 'spaces', got {self.STORAGE_BACKEND!r}"
            )

        if self.is_production and self.STORAGE_BACKEND != "spaces":
            # Section 11: App Platform erases the disk on every deployment,
            # so local storage in production loses every file the next time
            # anyone deploys. "local" is also the default, which means a
            # missing variable would fail this way quietly.
            raise ConfigError(
                "STORAGE_BACKEND must be 'spaces' in production: App Platform "
                "erases the disk on every deployment, so files kept on it are "
                f"lost. Got {self.STORAGE_BACKEND!r}."
            )

        if self.OFF_SHIFT_LIMIT_HOURS <= 0:
            raise ConfigError("OFF_SHIFT_LIMIT_HOURS must be greater than zero.")

        if not self.SECRET_KEY:
            if self.is_production:
                raise ConfigError("SECRET_KEY is required in production.")
            # Development and tests get a fixed, obviously-not-secret key so
            # sessions survive a reload.
            self.SECRET_KEY = "development-only-not-secret"

    def as_dict(self) -> dict:
        return {
            key: value
            for key, value in vars(self).items()
            if key.isupper() or key == "is_production"
        }
