from django.contrib.auth import get_user_model
from django.db import OperationalError, connection, transaction

from apps.core.db.locking import LockingError, lock_row
from apps.core.exceptions import ConflictError, PermissionDenied


def current_actor(actor, *, lock=False):
    """Reload authority and optionally hold it through the protected transaction."""
    actor_id = getattr(actor, "pk", None)
    user = get_user_model()
    current = user.objects.filter(pk=actor_id).first()
    if current is None:
        raise PermissionDenied("The acting account is unavailable.")
    if not lock:
        return current
    if not connection.in_atomic_block:
        raise LockingError("Authority locks require an enclosing transaction.")

    from apps.profiles.staff.models.staff_models import Staff

    # Follow the staff lifecycle's profile-before-account order. Avoid
    # waiting here because the caller may already hold housing record locks.
    staff_id = None
    if current.account_type == user.AccountType.STAFF:
        staff_id = Staff.objects.filter(user_id=actor_id).values_list("pk", flat=True).first()
    try:
        with transaction.atomic():
            if staff_id is not None:
                lock_row(Staff, staff_id, mode="shared", nowait=True)
            lock_row(user, actor_id, mode="shared", nowait=True)
    except (user.DoesNotExist, Staff.DoesNotExist):
        raise PermissionDenied("The acting account or staff profile is unavailable.") from None
    except OperationalError as exc:
        cause = exc.__cause__
        if (getattr(cause, "sqlstate", None) or getattr(cause, "pgcode", None)) != "55P03":
            raise
        raise ConflictError("Your authority is being updated. Reopen this operation and try again.") from None

    fresh = user.objects.get(pk=actor_id)
    if current.account_type != fresh.account_type:
        raise PermissionDenied("The acting account type changed.")
    if current.account_type == user.AccountType.STAFF:
        staff = Staff.objects.filter(pk=staff_id, user_id=actor_id).first()
        if staff is None:
            raise PermissionDenied("The acting staff profile is unavailable.")
        fresh.staff_profile = staff
    return fresh
