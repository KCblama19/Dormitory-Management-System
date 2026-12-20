from django.db.models import Q
from django.utils.functional import SimpleLazyObject

from apps.core.policies.base import BasePolicy

from .models import Notification


def inbox(actor):
    records = Notification.objects.filter(recipient=actor) if BasePolicy.is_active_account(actor) else Notification.objects.none()
    audience = Notification.Audience
    scope = Q(audience=audience.PERSONAL)
    if BasePolicy.is_global_admin(actor):
        scope |= Q(audience=audience.ADMIN)
    staff = BasePolicy.active_staff_profile(actor)
    if staff and staff.building_id:
        if BasePolicy.is_building_staff(actor) or BasePolicy.is_building_manager(actor):
            scope |= Q(building_id=staff.building_id, audience=audience.OPERATIONS)
        if BasePolicy.is_building_manager(actor):
            scope |= Q(building_id=staff.building_id, audience=audience.MANAGERS)
    return records.filter(scope)


def preview(request):
    def load():
        records = inbox(request.user)
        return {"unread": records.filter(read_at__isnull=True).count(), "recent": list(records[:5])}

    return {"notification_preview": SimpleLazyObject(load)}
