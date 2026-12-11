from datetime import datetime, timedelta, tzinfo
from functools import lru_cache
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError, available_timezones

from django.core.exceptions import ValidationError
from django.utils import timezone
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
def _choice_zones() -> tuple[ZoneInfo, ...]:
    return tuple(ZoneInfo(name) for name in sorted(available_timezones()))


def compact_utc_offset(zone: str | tzinfo, instant: datetime | None = None) -> str:
    """Return a compact UTC offset at an aware instant."""
    instant = instant if instant is not None else timezone.now()
    if timezone.is_naive(instant):
        raise ValueError("An aware instant is required to display a UTC offset.")
    zone = ZoneInfo(zone) if isinstance(zone, str) else zone
    offset = instant.astimezone(zone).utcoffset()
    minutes = abs(offset) // timedelta(minutes=1)
    hours, remainder = divmod(minutes, 60)
    sign = "-" if offset < timedelta(0) else "+"
    return f"UTC{sign}{hours}" + (f":{remainder:02}" if remainder else "")


def timezone_choices(instant: datetime | None = None) -> tuple[tuple[str, str], ...]:
    """Keep canonical values and label each choice with its current offset."""
    instant = instant if instant is not None else timezone.now()
    choices = []
    for zone in _choice_zones():
        name = zone.key
        region, _, location = name.replace("_", " ").rpartition("/")
        label = f"{compact_utc_offset(zone, instant)} — {location}"
        if region:
            label += f" ({region.replace('/', ' / ')})"
        choices.append((name, label))
    return tuple(choices)
