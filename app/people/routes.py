"""The People screens (specification section 7.7). Admin only."""

from __future__ import annotations

from datetime import UTC, datetime
from urllib.parse import urlsplit

from flask import Blueprint, current_app, flash, redirect, render_template, request, url_for
from flask_login import current_user
from sqlalchemy import select

from app.extensions import db
from app.models import TokenKind, User
from app.people.forms import PersonForm, timezone_choices
from app.services import people, tokens
from app.services.handover import whatsapp_link
from app.services.permissions import admin_required
from app.services.shifts import WEEKDAY_NAMES, describe

bp = Blueprint("people", __name__, url_prefix="/settings/people")


def now() -> datetime:
    return datetime.now(UTC)


def base_url() -> str:
    return current_app.config.get("APP_BASE_URL") or request.url_root


def _link_page(invite: people.InviteLink, heading: str, *, is_new: bool):
    """The one time a link can be seen (assumption A9: the app sends no email)."""
    return render_template(
        "people/invite_link.html",
        invite=invite,
        heading=heading,
        is_new=is_new,
        is_invite=invite.kind == TokenKind.INVITE.value,
        lasts=tokens.lifetime_words(invite.kind),
        send_url=whatsapp_link(invite.user.whatsapp, invite.message),
        # A link to localhost opens nothing on anybody else's phone.
        only_here=urlsplit(invite.url).hostname in {"localhost", "127.0.0.1", "::1"},
    )


def _form_for(user: User | None) -> PersonForm:
    if user is None:
        return PersonForm()

    form = PersonForm(obj=user)
    form.shifts.entries.clear()
    for shift in sorted(user.shifts, key=lambda item: (item.weekday, item.start_time)):
        entry = form.shifts.append_entry()
        entry.weekday.data = str(shift.weekday)
        entry.start_time.data = shift.start_time
        entry.end_time.data = shift.end_time
    if not form.shifts.entries:
        form.shifts.append_entry()
    return form


@bp.get("/")
@admin_required
def index():
    everyone = db.session.scalars(select(User).order_by(User.is_active.desc(), User.name)).all()
    return render_template(
        "people/index.html",
        people=everyone,
        describe_shift=describe,
        active_admins=people.active_admin_count(),
    )


@bp.route("/new", methods=["GET", "POST"])
@admin_required
def new():
    # Most people work where their admin does; it is one field to change.
    form = PersonForm(data={"timezone": current_user.timezone})
    if not form.shifts.entries:
        form.shifts.append_entry()

    if form.validate_on_submit():
        try:
            invite = people.create_person(
                name=form.name.data,
                email=form.email.data,
                whatsapp=form.whatsapp.data,
                role=form.role.data,
                timezone=form.timezone.data,
                shifts=form.shift_specs(),
                created_by=current_user,
                base_url=base_url(),
                now=now(),
            )
            db.session.commit()
        except people.PeopleError as exc:
            db.session.rollback()
            form.email.errors.append(str(exc))
        else:
            return _link_page(invite, f"{invite.user.name} is added", is_new=True)

    return render_template(
        "people/form.html",
        form=form,
        person=None,
        timezones=timezone_choices(),
        weekdays=WEEKDAY_NAMES,
        heading="Add a person",
    )


@bp.route("/<int:person_id>", methods=["GET", "POST"])
@admin_required
def edit(person_id: int):
    person = db.session.get(User, person_id)
    if person is None:
        from flask import abort

        abort(404)

    form = PersonForm() if request.method == "POST" else _form_for(person)

    if form.validate_on_submit():
        try:
            people.update_person(
                person,
                name=form.name.data,
                email=form.email.data,
                whatsapp=form.whatsapp.data,
                role=form.role.data,
                timezone=form.timezone.data,
                shifts=form.shift_specs(),
                now=now(),
            )
            db.session.commit()
        except people.LastAdmin as exc:
            db.session.rollback()
            form.role.errors.append(str(exc))
        except people.PeopleError as exc:
            db.session.rollback()
            form.email.errors.append(str(exc))
        else:
            flash(f"{person.name} is updated.", "success")
            return redirect(url_for("people.index"))

    return render_template(
        "people/form.html",
        form=form,
        person=person,
        timezones=timezone_choices(),
        weekdays=WEEKDAY_NAMES,
        heading=f"Edit {person.name}",
    )


@bp.post("/<int:person_id>/deactivate")
@admin_required
def deactivate(person_id: int):
    person = db.session.get(User, person_id)
    if person is None:
        from flask import abort

        abort(404)

    try:
        people.deactivate(person, actor=current_user, now=now())
        db.session.commit()
    except people.PeopleError as exc:
        db.session.rollback()
        flash(str(exc), "error")
    else:
        flash(f"{person.name} is deactivated and signed out everywhere.", "success")

    return redirect(url_for("people.index"))


@bp.post("/<int:person_id>/reactivate")
@admin_required
def reactivate(person_id: int):
    person = db.session.get(User, person_id)
    if person is None:
        from flask import abort

        abort(404)

    people.reactivate(person)
    db.session.commit()
    flash(f"{person.name} is active again.", "success")
    return redirect(url_for("people.index"))


@bp.post("/<int:person_id>/reset-link")
@admin_required
def reset_link(person_id: int):
    person = db.session.get(User, person_id)
    if person is None or not person.is_active:
        from flask import abort

        abort(404)

    invite = people.issue_reset(person, base_url=base_url(), now=now())
    db.session.commit()

    return _link_page(invite, f"A new link for {person.name}", is_new=False)


__all__ = ["bp"]
