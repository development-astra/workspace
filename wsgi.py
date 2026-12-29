"""WSGI entry point.

Used by Gunicorn (`wsgi:app`) and by every `flask --app wsgi ...` command.
"""

from __future__ import annotations

from dotenv import load_dotenv

# Load .env before the configuration is read. Real environment variables win.
load_dotenv(override=False)

from app import create_app

app = create_app()
