from django.core.exceptions import PermissionDenied

from apps.accommodations.models import Building
from apps.core.policies.base import BasePolicy


ADMIN_REPORTS = {"students", "imports"}


def report_buildings(actor, report):
    """Institutional directories and unscoped import batches follow their source views."""
    buildings = Building.objects.all()
    if BasePolicy.is_global_admin(actor):
        return buildings
    building = BasePolicy.managed_building(actor)
    if report not in ADMIN_REPORTS and BasePolicy.works_in_building(actor, building):
        return buildings.filter(pk=building.pk)
    raise PermissionDenied
