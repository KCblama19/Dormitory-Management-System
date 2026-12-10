from functools import lru_cache
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError, available_timezones

from django.core.exceptions import ValidationError
from django.utils.translation import gettext_lazy as _


def validate_iana_timezone(value: str) -> None:
    try:
        ZoneInfo(value)
    except (ValueError, ZoneInfoNotFoundError) as exc:
        raise ValidationError(
            _("Enter a valid IANA timezone, such as Asia/Shanghai."),
            code="invalid_timezone",
        ) from exc


@lru_cache(maxsize=1)
def timezone_choices():
    return tuple(
        (name, name.replace("_", " ").replace("/", " / "))
        for name in sorted(available_timezones())
    )
