"""Authentication.

Step 2 registers only the user loader, which Flask-Login needs before any page
can render. The login screen, invites and resets arrive in step 3.
"""

from __future__ import annotations

from flask import Flask, session

from app.extensions import db, login_manager

#: The session key holding the user's auth_version at sign-in (section 5).
AUTH_VERSION_KEY = "auth_version"


def register_auth(app: Flask) -> None:
    @login_manager.user_loader
    def load_user(user_id: str):
        from app.models import User

        try:
            key = int(user_id)
        except (TypeError, ValueError):
            return None

        user = db.session.get(User, key)
        if user is None or not user.is_active:
            return None

        # Section 5: auth_version is stored in the login session and any
        # mismatch is rejected. This is what makes logging out end the session
        # on every device (assumption A5), and what cuts off a deactivated
        # account immediately.
        if session.get(AUTH_VERSION_KEY) != user.auth_version:
            return None

        return user
