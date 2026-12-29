"""Email addresses as identifiers (specification section 5).

    email (unique, lower case)                                  -- section 5

The app sends no email in version 1 (assumption A9): an address identifies a
person and becomes a `mailto:` link on a handover note. So the check here is
for a well-formed address, not a deliverable one.

Special-use domains such as `.local` and `.test` are accepted. An installation
on a company intranet may legitimately use one, and since nothing is ever
sent, refusing them would lock people out for no benefit.
"""

from __future__ import annotations

from email_validator import EmailNotValidError, validate_email

MAX_EMAIL_LENGTH = 254


class InvalidEmail(ValueError):
    """The address is not well formed."""


def normalise_email(value: str) -> str:
    """Return *value* lower-cased and trimmed, or raise :class:`InvalidEmail`."""
    candidate = (value or "").strip()
    if not candidate:
        raise InvalidEmail("Enter an email address.")
    if len(candidate) > MAX_EMAIL_LENGTH:
        raise InvalidEmail(f"An email address can be at most {MAX_EMAIL_LENGTH} characters.")

    try:
        result = validate_email(
            candidate,
            # Nothing is sent, so there is no point asking DNS.
            check_deliverability=False,
            # Allows .local, .test and similar. See the module docstring.
            test_environment=True,
        )
    except EmailNotValidError as exc:
        raise InvalidEmail("Enter a valid email address.") from exc

    return result.normalized.lower()


def is_valid_email(value: str) -> bool:
    try:
        normalise_email(value)
    except InvalidEmail:
        return False
    return True
