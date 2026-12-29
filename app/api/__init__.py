"""The JSON API (specification section 6).

Routes under /api return JSON and need a CSRF token in the X-CSRFToken
header for every change.
"""

from app.api.routes import bp

__all__ = ["bp"]
