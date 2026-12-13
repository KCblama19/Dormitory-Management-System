from django.contrib.auth import get_user_model

from apps.core.exceptions import PermissionDenied


def current_actor(actor):
    """Reload authority before a protected write, including cached profile relations."""
    actor_id = getattr(actor, "pk", None)
    current = get_user_model().objects.filter(pk=actor_id).first()
    if current is None:
        raise PermissionDenied("The acting account is unavailable.")
    return current
