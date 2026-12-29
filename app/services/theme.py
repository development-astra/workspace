"""Day, night and auto (specification section 8.5).

The choice is saved on the profile and in a cookie, so the login page — which
nobody is signed in to — still matches. The cookie is the only source the
before-paint script can read, which is what keeps the first paint correct.
"""

from __future__ import annotations

from flask import Response

THEME_COOKIE = "astra_theme"
VALID_THEMES = ("light", "dark", "auto")
DEFAULT_THEME = "auto"

# A year. The cookie carries a display preference, nothing identifying.
COOKIE_MAX_AGE = 365 * 24 * 60 * 60


def normalise(value: str | None) -> str:
    """Return a theme we recognise, falling back to auto."""
    if value in VALID_THEMES:
        return value
    return DEFAULT_THEME


def theme_for_request(cookie_value: str | None, user=None) -> str:
    """The profile wins when someone is signed in; otherwise the cookie."""
    if user is not None and getattr(user, "is_authenticated", False):
        stored = getattr(user, "theme", None)
        if stored in VALID_THEMES:
            return stored
    return normalise(cookie_value)


def remember(response: Response, theme: str) -> Response:
    """Write the theme cookie onto *response*."""
    response.set_cookie(
        THEME_COOKIE,
        normalise(theme),
        max_age=COOKIE_MAX_AGE,
        httponly=False,  # the before-paint script has to read it
        samesite="Lax",
        secure=response.headers.get("X-Forwarded-Proto") == "https",
        path="/",
    )
    return response
