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
from app.services import handover, login_attempts, tokens
from app.services.passwords import MIN_LENGTH, hash_password, needs_rehash, verify_password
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


def _tasks_in_hand(user_id: int) -> list[dict]:
    """What the "Before you go" page lists (section 4.5, point 2).

    Each entry carries the draft the member may already have written, so
    they are never asked to type something they have typed once.
    """
    from app.models import Task
    from app.services.permissions import visible_tasks

    rows = handover.open_sessions_of(user_id)
    # Through the one listing helper, like everything else. A member holding
    # a session is always an assignee, so this changes nothing today; going
    # round it would be one more place to get the 404 rule wrong tomorrow.
    tasks = {
        task.id: task
        for task in db.session.scalars(
            visible_tasks(current_user).where(Task.id.in_([row.task_id for row in rows] or [0]))
        )
    }
    return [
        {
            "task": tasks[row.task_id],
            "done": row.draft_done or "",
            "not_done": row.draft_not_done or "",
        }
        for row in rows
        if row.task_id in tasks
    ]


def _sign_out(user_id: int) -> None:
    """End this login everywhere (assumption A5), inside the caller's work."""
    user = db.session.get(User, user_id)
    if user is not None:
        user.auth_version += 1


@bp.route("/logout", methods=["GET", "POST"])
@login_required
def logout():
    """Section 4.5, the whole of it.

    With nothing in hand this is one press. With open work it asks for the
    two notes per task, and either answer - written or not - ends every
    session and the login together, in one transaction. If any part of that
    fails the member stays exactly as they were and is told so, because a
    member logged out with a task still locked to them is the one outcome
    nobody can fix from inside the application.
    """
    moment = now()
    user_id = current_user.id

    # Section 4.6: a session that ran out while they were away is a shift
    # end, not a logout, and is settled before anything is listed or asked.
    for row in handover.open_sessions_of(user_id):
        handover.settle_if_due(row.task_id, now=moment)
    db.session.commit()

    in_hand = _tasks_in_hand(user_id)

    if request.method == "GET":
        return render_template("auth/logout.html", in_hand=in_hand)

    choice = request.form.get("choice", "without-notes")
    notes: dict[int, tuple[str, str]] = {}
    missing: set[int] = set()

    if choice == "with-notes":
        # Section 4.5, point 3: both fields, for every listed task.
        for entry in in_hand:
            task_id = entry["task"].id
            done = request.form.get(f"done-{task_id}", "")
            not_done = request.form.get(f"not_done-{task_id}", "")
            notes[task_id] = (done, not_done)
            if not done.strip() or not not_done.strip():
                missing.add(task_id)
            entry["done"], entry["not_done"] = done, not_done

        if missing:
            return (
                render_template(
                    "auth/logout.html",
                    in_hand=in_hand,
                    missing=missing,
                    error=(
                        "Say what is done and what is not done for each task, "
                        "or leave without notes."
                    ),
                ),
                200,
            )

    try:
        handover.end_sessions_for_logout(user_id, notes, now=moment)
        _sign_out(user_id)
        db.session.commit()
    except Exception:
        # Section 4.5, point 5: they stay logged in and see an error.
        db.session.rollback()
        log.exception("logout failed for user %s", user_id)
        return (
            render_template(
                "auth/logout.html",
                in_hand=_tasks_in_hand(user_id),
                error=(
                    "We could not hand your tasks over, so you are still signed in "
                    "and nothing has changed. Try again in a moment."
                ),
            ),
            200,
        )

    logout_user()
    session.clear()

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
        "auth/set_password.html",
        form=form,
        heading=heading,
        user=user,
        kind=kind,
        min_length=MIN_LENGTH,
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
