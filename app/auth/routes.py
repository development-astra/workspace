"""Signing in and out, invites and resets (sections 4.5, 6, 7.7 and 12)."""

from __future__ import annotations

import logging
from datetime import UTC, datetime

from flask import (
    Blueprint,
    abort,
    flash,
    make_response,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from flask_login import current_user, login_required, login_user, logout_user
from sqlalchemy import select

from app.auth import AUTH_VERSION_KEY
from app.auth.forms import LoginForm, SetPasswordForm
from app.extensions import db, limiter
from app.models import TokenKind, User
from app.services import login_attempts, tokens
from app.services.passwords import hash_password, needs_rehash, verify_password
from app.services.theme import VALID_THEMES, remember

bp = Blueprint("auth", __name__)
log = logging.getLogger(__name__)

#: Section 12: the same message whether or not the email exists.
SAME_ERROR = "That email address and password do not match."


def now() -> datetime:
    return datetime.now(UTC)


def client_address() -> str:
    """The caller's address, trusting proxies only as far as configured."""
    return request.remote_addr or ""


def _safe_next(target: str | None) -> str:
    """Only ever redirect within this application."""
    if not target or not target.startswith("/") or target.startswith("//"):
        return url_for("shell.home")
    return target


def _start_session(user: User, remember_me: bool) -> None:
    """Sign the user in and pin the session to their auth_version."""
    login_user(user, remember=remember_me)
    session.permanent = True
    # Section 5: a mismatch rejects the session, which is what makes logging
    # out end it everywhere (assumption A5).
    session[AUTH_VERSION_KEY] = user.auth_version


@bp.route("/login", methods=["GET", "POST"])
@limiter.limit("30 per minute", methods=["POST"])
def login():
    if current_user.is_authenticated:
        return redirect(url_for("shell.home"))

    form = LoginForm()

    if form.validate_on_submit():
        moment = now()
        email = form.email.data.strip().lower()
        address = client_address()

        # Checked before the password, so a held account costs a request
        # rather than an Argon2 verification (section 12).
        throttle = login_attempts.check(email, address, moment)
        if not throttle.allowed:
            db.session.commit()
            log.warning("Sign-in throttled on %s", throttle.scope)
            return (
                render_template("auth/login.html", form=form, error=throttle.message),
                429,
            )

        user = db.session.scalar(select(User).where(User.email == email))
        # Verified even when there is no user, so the reply takes the same
        # time either way and cannot be used to discover who has an account.
        stored_hash = user.password_hash if user else None
        password_ok = verify_password(stored_hash, form.password.data)

        if user is None or not user.is_active or not password_ok:
            login_attempts.record_failure(email, address, moment)
            db.session.commit()
            return render_template("auth/login.html", form=form, error=SAME_ERROR), 401

        login_attempts.record_success(email, address, moment)

        if needs_rehash(user.password_hash):
            user.password_hash = hash_password(form.password.data)

        user.last_seen_at = moment
        _start_session(user, bool(form.remember.data))
        db.session.commit()

        response = redirect(_safe_next(request.args.get("next")))
        # Keep the cookie in step with the profile, so the login page matches
        # next time (section 8.5).
        return remember(response, user.theme)

    error = SAME_ERROR if request.method == "POST" else None
    return render_template("auth/login.html", form=form, error=error)


@bp.route("/logout", methods=["GET", "POST"])
@login_required
def logout():
    """Section 4.5.

    Step 3 handles the simple case: no open work sessions. The "Before you go"
    page, and ending open sessions, arrive with the handover service in step 6.
    """
    if request.method == "GET":
        return render_template("auth/logout.html")

    user = db.session.get(User, current_user.id)
    if user is not None:
        # Assumption A5: logging out ends the login on every device.
        user.auth_version += 1
    logout_user()
    session.clear()
    db.session.commit()

    flash("You are signed out.", "info")
    return redirect(url_for("auth.login"))


def _set_password_page(kind: str, token: str, heading: str, success: str):
    """Shared by the invite and reset pages: both set a password once."""
    moment = now()
    record = tokens.look_up(token, kind, moment)
    if record is None:
        # One page for unknown, expired and already-used, so a visitor learns
        # nothing from which message they get (section 12).
        return render_template("auth/token_invalid.html", kind=kind), 404

    user = db.session.get(User, record.user_id)
    form = SetPasswordForm(name=user.name, email=user.email)

    if form.validate_on_submit():
        user.password_hash = hash_password(form.password.data)
        # Section 5: a password change ends every existing session.
        user.auth_version += 1
        tokens.spend(record, moment)
        db.session.commit()

        flash(success, "success")
        return redirect(url_for("auth.login"))

    return render_template(
        "auth/set_password.html", form=form, heading=heading, user=user, kind=kind
    )


@bp.route("/invite/<token>", methods=["GET", "POST"])
@limiter.limit("20 per minute")
def accept_invite(token: str):
    return _set_password_page(
        TokenKind.INVITE.value,
        token,
        heading="Choose a password",
        success="Your password is set. Sign in to start.",
    )


@bp.route("/reset/<token>", methods=["GET", "POST"])
@limiter.limit("20 per minute")
def reset_password(token: str):
    return _set_password_page(
        TokenKind.RESET.value,
        token,
        heading="Choose a new password",
        success="Your password is changed. Sign in with it.",
    )


@bp.post("/settings/theme")
@login_required
def set_theme():
    """Save the theme on the profile as well as the cookie (section 8.5).

    The page has already applied the choice; this only makes it stick, so an
    empty 204 is the whole answer.
    """
    choice = request.form.get("theme", "")
    if choice not in VALID_THEMES:
        abort(400)

    user = db.session.get(User, current_user.id)
    user.theme = choice
    db.session.commit()

    return remember(make_response("", 204), choice)
