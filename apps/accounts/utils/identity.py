"""Helpers for internal account names and age validation.

Student and staff institutional IDs belong to their respective profile
models. Internal usernames are unrelated to those public identifiers.
"""

import uuid
from datetime import date

from django.contrib.auth import get_user_model


def generate_internal_username(role=None) -> str:
    """Return a generated username with a readable account-type prefix.

    The User model's unique constraint provides the final collision check.
    Callers should not expose this username as a student or staff ID.
    """
    User = get_user_model()
    prefixes = {
        User.AccountType.STUDENT: "STUDENT",
        User.AccountType.STAFF: "STAFF",
        User.AccountType.ADMIN: "ADMIN",
    }
    prefix = prefixes.get(role, "USER")
    return f"{prefix}_{uuid.uuid4().hex[:10]}"


def get_user_age(date_of_birth: date) -> int:
    """Return completed years, rejecting dates in the future.

    A February 29 birthday counts as reached on March 1 in non-leap years.
    """
    if not isinstance(date_of_birth, date):
        raise TypeError("date_of_birth must be a date instance.")

    today = date.today()
    if date_of_birth > today:
        raise ValueError("Date of birth cannot be in the future.")

    years = today.year - date_of_birth.year
    birthday_not_reached = (today.month, today.day) < (
        date_of_birth.month,
        date_of_birth.day,
    )
    return years - int(birthday_not_reached)
