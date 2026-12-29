"""Password hashing and strength (specification section 12).

    Hash passwords with Argon2id. Minimum 12 characters, and reject common
    passwords.

The common-password check is not a plain membership test. People defeat those
by decorating a common word: `password` becomes `P@ssw0rd2026!`, which is
sixteen characters and would otherwise pass. A candidate is therefore reduced
to its base word before being compared.
"""

from __future__ import annotations

import functools
import pathlib
import re
from itertools import pairwise

from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

from app.extensions import password_hasher

MIN_LENGTH = 12
MAX_LENGTH = 1024  # A guard against sending megabytes into the hasher.

COMMON_PASSWORDS_FILE = (
    pathlib.Path(__file__).resolve().parent.parent / "data" / "common-passwords.txt"
)

# Undoing the usual substitutions before comparing.
LEET = str.maketrans(
    {
        "@": "a",
        "4": "a",
        "3": "e",
        "1": "i",
        "!": "i",
        "0": "o",
        "$": "s",
        "5": "s",
        "7": "t",
    }
)

_TRAILING_NOISE = re.compile(r"[^a-z]+$")
_LEADING_NOISE = re.compile(r"^[^a-z]+")


class PasswordRejected(ValueError):
    """The password does not meet section 12's rules."""


@functools.lru_cache(maxsize=1)
def _common_passwords() -> frozenset[str]:
    if not COMMON_PASSWORDS_FILE.is_file():
        raise RuntimeError(
            f"The common-password list is missing from {COMMON_PASSWORDS_FILE}. "
            "Section 12 requires common passwords to be rejected."
        )
    return frozenset(
        line.strip().lower()
        for line in COMMON_PASSWORDS_FILE.read_text(encoding="utf-8", errors="ignore").splitlines()
        if line.strip()
    )


def _trim(form: str) -> str:
    """Strip decoration from both ends: "password2026!" -> "password"."""
    return _TRAILING_NOISE.sub("", _LEADING_NOISE.sub("", form))


def _variants(password: str) -> set[str]:
    """The forms of *password* worth comparing against the list.

    Trimming happens before the substitutions are undone, not after. Undoing
    them first turns the 0 in a year into an "o" — "p@ssword2026" becomes
    "password2o26" — and the decoration can no longer be stripped.
    """
    lowered = password.strip().lower()

    forms = {lowered, lowered.translate(LEET)}
    for form in list(forms):
        trimmed = _trim(form)
        forms.add(trimmed)
        # Trim first, then undo the substitutions on what is left.
        forms.add(_trim(form).translate(LEET))

    return {form for form in forms if form}


def is_common(password: str) -> bool:
    """True when *password* is, or merely decorates, a well-known password.

    A long passphrase that happens to contain a common word is not caught:
    only the whole candidate, reduced to its base, is compared.
    """
    common = _common_passwords()
    return any(form in common for form in _variants(password))


def _is_trivial_pattern(password: str) -> bool:
    """One repeated character, a repeated pair, a run, or digits only."""
    lowered = password.lower()

    if len(set(lowered)) <= 2:
        return True

    # All digits is weak at any length: a PIN is not a password.
    if lowered.isdigit():
        return True

    for size in (1, 2, 3):
        unit = lowered[:size]
        whole_units = lowered[: len(lowered) - len(lowered) % size]
        repeats = len(lowered) // size
        if unit and repeats >= 4 and unit * repeats == whole_units:
            return True

    runs = 0
    for first, second in pairwise(lowered):
        if ord(second) - ord(first) == 1:
            runs += 1
            if runs >= len(lowered) - 2:
                return True
        else:
            runs = 0
    return False


def _personal_fragments(name: str | None, email: str | None) -> list[str]:
    fragments: list[str] = []
    if name:
        fragments.append(re.sub(r"\s+", "", name).lower())
        fragments += [part.lower() for part in name.split() if len(part) >= 4]
    if email:
        local = email.split("@")[0].lower()
        fragments.append(local)
        fragments += [part for part in re.split(r"[._\-+]", local) if len(part) >= 4]
    return [fragment for fragment in fragments if len(fragment) >= 4]


def check_password(
    password: str, *, name: str | None = None, email: str | None = None
) -> list[str]:
    """Return every problem with *password*, as sentences fit to show a person."""
    problems: list[str] = []

    if len(password) < MIN_LENGTH:
        problems.append(f"Use at least {MIN_LENGTH} characters.")
    if len(password) > MAX_LENGTH:
        problems.append(f"Use at most {MAX_LENGTH} characters.")
    if password != password.strip():
        problems.append("Remove the spaces at the start or end.")

    if is_common(password):
        problems.append(
            "That is one of the most common passwords, even with numbers or "
            "symbols added. Choose something else."
        )
    elif _is_trivial_pattern(password):
        problems.append("That is too easy to guess. Avoid repeats and runs like abcdefgh.")

    lowered = password.lower()
    for fragment in _personal_fragments(name, email):
        if fragment in lowered:
            problems.append("Do not use your name or email address in your password.")
            break

    return problems


def validate_password(password: str, *, name: str | None = None, email: str | None = None) -> None:
    """Raise :class:`PasswordRejected` if *password* breaks any section 12 rule."""
    problems = check_password(password, name=name, email=email)
    if problems:
        raise PasswordRejected(" ".join(problems))


def hash_password(password: str) -> str:
    """Hash with Argon2id (section 12)."""
    return password_hasher.hash(password)


def verify_password(stored_hash: str | None, password: str) -> bool:
    """Check *password* against *stored_hash*, never raising.

    A user who has not yet accepted their invite has no hash. That must read
    as "wrong password", not as an error, so the login screen cannot be used
    to tell the two apart (section 12).
    """
    if not stored_hash:
        return False
    try:
        return password_hasher.verify(stored_hash, password)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def needs_rehash(stored_hash: str) -> bool:
    """True when the stored hash uses older parameters than we now use."""
    try:
        return password_hasher.check_needs_rehash(stored_hash)
    except (InvalidHashError, VerificationError):
        return False
