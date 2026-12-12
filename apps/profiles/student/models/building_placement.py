from django.conf import settings
from django.contrib.postgres.constraints import ExclusionConstraint
from django.contrib.postgres.fields import DateRangeField
from django.db import models
from django.db.models.functions import Cast, Now

from apps.core.abstract_models.timestamp_models import TimeStampModel
from apps.profiles.student.models.campus_assignment import StudentAssignCampus


class BuildingPlacementQuerySet(models.QuerySet):
    def effective_on(self, day=None):
        campus_ids = StudentAssignCampus.objects.covering_date(day).order_by().values("pk")
        local_day = day if day is not None else Cast(
            models.Func("building__campus__timezone", Now(), function="timezone"), models.DateField()
        )
        valid = models.Q(
            campus_placement_id__in=campus_ids, building__campus_id=models.F("campus_placement__campus_id"),
            start_date__lte=local_day,
        ) & (models.Q(end_date__isnull=True) | models.Q(end_date__gt=local_day))
        competing = self.model.objects.filter(
            valid, campus_placement__student_id=models.OuterRef("campus_placement__student_id")
        ).exclude(pk=models.OuterRef("pk"))
        return self.filter(valid).filter(~models.Exists(competing))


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
    ended_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT,
        related_name="building_placements_ended",
    )
    end_reason = models.CharField(max_length=255, blank=True)
    objects = BuildingPlacementQuerySet.as_manager()

    def __str__(self):
        return f"{self.building.name} · {self.start_date}"

    class Meta:
        app_label = "profiles"
        constraints = [
            ExclusionConstraint(
                name="no_overlapping_building_placement",
                expressions=[
                    ("campus_placement", "="),
                    (models.Func("start_date", "end_date", function="DATERANGE", output_field=DateRangeField()), "&&"),
                ],
            ),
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
