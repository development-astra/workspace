"""Forms for signing in and setting a password (sections 7, 12)."""

from __future__ import annotations

from flask_wtf import FlaskForm
from wtforms import BooleanField, PasswordField, StringField
from wtforms.validators import DataRequired, Length, ValidationError

from app.services.emails import InvalidEmail, normalise_email
from app.services.passwords import MAX_LENGTH, MIN_LENGTH, check_password


class LoginForm(FlaskForm):
    email = StringField(
        "Email",
        validators=[DataRequired("Enter your email address."), Length(max=254)],
    )
    password = PasswordField("Password", validators=[DataRequired("Enter your password.")])
    remember = BooleanField("Keep me signed in")

    def validate_email(self, field) -> None:
        try:
            field.data = normalise_email(field.data)
        except InvalidEmail as exc:
            raise ValidationError(str(exc)) from exc


class SetPasswordForm(FlaskForm):
    """Used for an invite, a reset, and changing your own password."""

    password = PasswordField(
        "New password",
        validators=[
            DataRequired("Choose a password."),
            Length(min=MIN_LENGTH, message=f"Use at least {MIN_LENGTH} characters."),
            Length(max=MAX_LENGTH, message=f"Use at most {MAX_LENGTH} characters."),
        ],
    )
    confirm = PasswordField(
        "Repeat the password", validators=[DataRequired("Repeat the password.")]
    )

    def __init__(self, *args, name: str | None = None, email: str | None = None, **kwargs):
        super().__init__(*args, **kwargs)
        self._name = name
        self._email = email

    def validate(self, extra_validators=None) -> bool:
        if not super().validate(extra_validators):
            return False

        if self.password.data != self.confirm.data:
            self.confirm.errors.append("The two passwords do not match.")
            return False

        # Section 12: minimum length, and common passwords rejected.
        problems = check_password(self.password.data, name=self._name, email=self._email)
        if problems:
            self.password.errors.extend(problems)
            return False

        return True
