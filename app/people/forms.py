"""Forms for the People screens (specification section 7.7)."""

from __future__ import annotations

import re
import zoneinfo

from flask_wtf import FlaskForm
from wtforms import FieldList, FormField, SelectField, StringField, TimeField
from wtforms.fields.choices import SelectChoice
from wtforms.validators import DataRequired, Length, Optional, ValidationError

from app.models import Role
from app.services.emails import InvalidEmail, normalise_email
from app.services.shifts import WEEKDAY_NAMES, ShiftOverlap, ShiftSpec, validate_shift_set

E164 = re.compile(r"^\+[1-9]\d{1,14}$")


def timezone_choices() -> list[tuple[str, str]]:
    return [(name, name) for name in sorted(zoneinfo.available_timezones())]


class ShiftForm(FlaskForm):
    """One weekly shift. Part of PersonForm, never submitted alone."""

    class Meta:
        csrf = False

    weekday = SelectField(
        "Day",
        choices=[SelectChoice(str(number), name) for number, name in enumerate(WEEKDAY_NAMES)],
        validators=[Optional()],
    )
    start_time = TimeField("Starts", validators=[Optional()])
    end_time = TimeField("Ends", validators=[Optional()])

    @property
    def is_blank(self) -> bool:
        return self.start_time.data is None and self.end_time.data is None

    @property
    def is_half_filled(self) -> bool:
        return (self.start_time.data is None) != (self.end_time.data is None)

    def to_spec(self) -> ShiftSpec:
        return ShiftSpec(
            weekday=int(self.weekday.data),
            start_time=self.start_time.data,
            end_time=self.end_time.data,
        )


class PersonForm(FlaskForm):
    """Section 7.7: name, email, WhatsApp with country code, role, time zone,
    and at least one weekly shift for members."""

    name = StringField(
        "Name", validators=[DataRequired("Enter their name."), Length(min=1, max=120)]
    )
    email = StringField(
        "Email",
        validators=[DataRequired("Enter their email address."), Length(max=254)],
    )
    whatsapp = StringField(
        "WhatsApp number",
        validators=[DataRequired("Enter their WhatsApp number, with country code.")],
    )
    role = SelectField(
        "Role",
        choices=[
            SelectChoice(Role.MEMBER.value, "Member"),
            SelectChoice(Role.ADMIN.value, "Admin"),
        ],
        validators=[DataRequired()],
    )
    timezone = StringField("Time zone", validators=[DataRequired("Choose a time zone.")])
    shifts = FieldList(FormField(ShiftForm), min_entries=1, max_entries=21)

    def validate_email(self, field) -> None:
        try:
            field.data = normalise_email(field.data)
        except InvalidEmail as exc:
            raise ValidationError(str(exc)) from exc

    def validate_whatsapp(self, field) -> None:
        value = re.sub(r"[\s()\-.]", "", field.data or "")
        if not E164.match(value):
            raise ValidationError(
                "Use the full number with country code, for example +15550100123."
            )
        field.data = value

    def validate_timezone(self, field) -> None:
        try:
            zoneinfo.ZoneInfo(field.data)
        except Exception as exc:
            raise ValidationError("That is not a known time zone. Pick one from the list.") from exc

    def shift_specs(self) -> list[ShiftSpec]:
        return [entry.form.to_spec() for entry in self.shifts if not entry.form.is_blank]

    def validate(self, extra_validators=None) -> bool:
        if not super().validate(extra_validators):
            return False

        # One time without the other is a slip. Guessing midnight for it would
        # hand somebody's tasks over at the wrong hour (D124).
        if any(entry.form.is_half_filled for entry in self.shifts):
            self.shifts.errors.append("Each shift needs a start and an end time.")
            return False

        # Section 7.7: members need at least one shift. Admins are not
        # assigned tasks (assumption A1), so they need none.
        try:
            validate_shift_set(
                self.shift_specs(),
                require_at_least_one=self.role.data == Role.MEMBER.value,
            )
        except ShiftOverlap as exc:
            self.shifts.errors.append(str(exc))
            return False

        return True
