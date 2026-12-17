from django.contrib.auth import get_user_model
from django.db import connection

from .events import EVENTS
from .models import Notification


Audience = Notification.Audience


def publish(event, *, recipients, target=None, occurrence=None, building=None, audience=Audience.PERSONAL):
    """Persist an event inside its caller's business transaction.

    Keys identify a business occurrence, independent of read state. A retry
    of the same occurrence leaves the original row and timestamp intact.
    """
    if not connection.in_atomic_block:
        raise RuntimeError("Notifications require an enclosing transaction.")
    content = EVENTS[event]
    if content.destination and target is None and content.destination != "profile":
        raise ValueError("This notification requires a destination record.")
    target_id = str(target) if target is not None else ""
    key = f"{target_id}:{occurrence if occurrence is not None else ''}"
    recipients = sorted({recipient for recipient in recipients if recipient is not None})
    Notification.objects.bulk_create(
        [
            Notification(recipient_id=recipient, event=event, event_key=key, target_id=target_id,
                         building=building, audience=audience)
            for recipient in recipients
        ],
        ignore_conflicts=True,
    )


def notify_operations(event, *, target, building=None, audience=Audience.MANAGERS, exclude=None, occurrence=None):
    """Notify local decision makers or operators, or administrators for global decisions."""
    users = get_user_model().objects.filter(is_active=True, accountStatus="ACTIVE")
    if audience == Audience.ADMIN:
        users = users.filter(account_type="ADMIN")
    else:
        roles = ("BUILDING_MANAGER",)
        if audience == Audience.OPERATIONS:
            roles += ("BUILDING_STAFF",)
        users = users.filter(account_type="STAFF", staff_profile__status="ACTIVE",
                             staff_profile__building=building, staff_profile__role__in=roles)
    publish(event, target=target, occurrence=occurrence, building=building, audience=audience,
            recipients=users.exclude(pk=exclude).values_list("pk", flat=True))
