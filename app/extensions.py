"""Flask extension objects.

Kept in their own module so models, blueprints and the CLI can import them
without importing the application factory, which would be circular.
"""

from __future__ import annotations

from argon2 import PasswordHasher
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address
from flask_login import LoginManager
from flask_migrate import Migrate
from flask_sqlalchemy import SQLAlchemy
from flask_wtf.csrf import CSRFProtect
from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    """Declarative base for every model (SQLAlchemy 2 style)."""


db = SQLAlchemy(model_class=Base)
migrate = Migrate()
csrf = CSRFProtect()
login_manager = LoginManager()

# Section 12: Argon2id. These are the argon2-cffi defaults, which follow the
# RFC 9106 low-memory profile.
password_hasher = PasswordHasher()

# Section 12 / decision D5: these are coarse per-process limits. Login attempt
# counting, which has to be shared and durable, lives in PostgreSQL instead.
limiter = Limiter(key_func=get_remote_address, default_limits=[])
