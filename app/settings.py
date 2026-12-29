"""Your own account: profile, password and appearance (section 6, 8.5)."""

from __future__ import annotations

import zoneinfo
from datetime import UTC, datetime

from flask import Blueprint, flash, redirect, render_template, url_for
from flask_login import current_user, login_required
from flask_wtf import FlaskForm
from wtforms import SelectField, StringField
from wtforms.fields.choices import SelectChoice
from wtforms.validators import DataRequired, Length, ValidationError

from app.auth import AUTH_VERSION_KEY
from app.auth.forms import SetPasswordForm
from app.extensions import db
from app.models import Theme, User
from app.services.passwords import hash_password, verify_password
from app.services.permissions import is_admin
from app.services.shifts import describe
from app.services.theme import remember

bp = Blueprint("settings", __name__, url_prefix="/settings")


class ProfileForm(FlaskForm):
    """Name, time zone and theme. Email, role and shifts are an admin's to set."""

    name = StringField("Name", validators=[DataRequired("Enter your name."), Length(max=120)])
    timezone = StringField("Time zone", validators=[DataRequired("Choose a time zone.")])
    theme = SelectField(
        "Appearance",
        choices=[
            SelectChoice(Theme.LIGHT.value, "Day"),
            SelectChoice(Theme.DARK.value, "Night"),
            SelectChoice(Theme.AUTO.value, "Auto"),
        ],
    )

    def validate_timezone(self, field) -> None:
        try:
            zoneinfo.ZoneInfo(field.data)
        except Exception as exc:
            raise ValidationError("That is not a known time zone.") from exc


class ChangePasswordForm(SetPasswordForm):
    current = StringField(
        "Current password",
        validators=[DataRequired("Enter your current password.")],
    )


@bp.get("/")
@login_required
def index():
    return redirect(url_for("settings.profile"))


@bp.route("/profile", methods=["GET", "POST"])
@login_required
def profile():
    user = db.session.get(User, current_user.id)
    form = ProfileForm(obj=user)

    if form.validate_on_submit():
        changed_timezone = user.timezone != form.timezone.data
        user.name = form.name.data.strip()
        user.timezone = form.timezone.data
        user.theme = form.theme.data
        db.session.commit()

        if changed_timezone:
            # Section 4.6: open sessions are recalculated when a time zone
            # changes. Wired to the handover service in step 6.
            pass

        flash("Your profile is saved.", "success")
        response = redirect(url_for("settings.profile"))
        return remember(response, user.theme)

    return render_template(
        "settings/profile.html",
        form=form,
        user=user,
        timezones=sorted(zoneinfo.available_timezones()),
        describe_shift=describe,
        show_admin_links=is_admin(current_user),
    )


@bp.route("/password", methods=["GET", "POST"])
@login_required
def password():
    user = db.session.get(User, current_user.id)
    form = ChangePasswordForm(name=user.name, email=user.email)

    if form.validate_on_submit():
        if not verify_password(user.password_hash, form.current.data):
            form.current.errors.append("That is not your current password.")
        else:
            user.password_hash = hash_password(form.password.data)
            # Section 5: a password change ends every other session.
            user.auth_version += 1
            db.session.commit()

            from flask import session

            session[AUTH_VERSION_KEY] = user.auth_version
            flash("Your password is changed. Other devices are signed out.", "success")
            return redirect(url_for("settings.profile"))

    return render_template("settings/password.html", form=form)


def now() -> datetime:
    return datetime.now(UTC)
