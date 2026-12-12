from django.conf import settings
from django.db import models

from apps.core.abstract_models.timestamp_models import TimeStampModel


class StudentBuildingPlacement(TimeStampModel):
    """Explicit institutional building authorization within a recorded campus placement."""

    campus_placement = models.ForeignKey(
        "profiles.StudentAssignCampus", on_delete=models.PROTECT, related_name="building_placements"
    )
    building = models.ForeignKey(
        "accommodations.Building", on_delete=models.PROTECT, related_name="student_placements"
    )
    start_date = models.DateField()
    end_date = models.DateField(null=True, blank=True)
    authorized_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    reason = models.CharField(max_length=255)

    class Meta:
        app_label = "profiles"
        constraints = [
            models.CheckConstraint(
                condition=models.Q(end_date__isnull=True) | models.Q(end_date__gt=models.F("start_date")),
                name="building_placement_positive_interval",
            ),
            models.UniqueConstraint(
                fields=["campus_placement"],
                condition=models.Q(end_date__isnull=True),
                name="one_open_building_per_campus_placement",
            ),
        ]
