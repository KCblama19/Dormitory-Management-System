from django.core.exceptions import ValidationError
from django.contrib.postgres.constraints import ExclusionConstraint
from django.contrib.postgres.fields import DateRangeField
from django.db import models
from django.utils.translation import gettext_lazy as _

from apps.core.abstract_models.timestamp_models import TimeStampModel
from apps.profiles.student.models.managers.campusAssignmentQuerySet import (
    StudentAssignCampusQuerySet,
)


class StudentAssignCampus(TimeStampModel):
    """Track a student's academic campus placement and arrival."""

    class AssignmentStatus(models.TextChoices):
        ACTIVE = "ACTIVE", _("Active")
        ENDED = "ENDED", _("Ended")
        TRANSFERRED = "TRANSFERRED", _("Transferred")

    student = models.ForeignKey(
        "profiles.Student",
        on_delete=models.PROTECT,
        related_name="campus_assignments",
    )
    campus = models.ForeignKey(
        "accommodations.Campus",
        on_delete=models.PROTECT,
        related_name="student_assignments",
    )
    academic_year = models.ForeignKey(
        "profiles.AcademicYear",
        on_delete=models.PROTECT,
        related_name="campus_assignments",
    )
    campus_arrival_date = models.DateTimeField(
        _("Actual campus arrival"),
        blank=True,
        null=True,
        help_text=_("The time the student actually arrived at this campus, if recorded."),
    )
    start_date = models.DateField(_("Assignment start date"))
    end_date = models.DateField(_("Assignment end date"), blank=True, null=True)
    status = models.CharField(
        _("Assignment status"),
        max_length=20,
        choices=AssignmentStatus,
        default=AssignmentStatus.ACTIVE,
    )
    reason = models.CharField(
        _("Assignment reason"),
        max_length=255,
        blank=True,
        help_text=_("Optional explanation for the assignment or transfer."),
    )

    history_decision = models.OneToOneField(
        "profiles.AcademicHistoryReview", on_delete=models.PROTECT, null=True, blank=True,
        editable=False, related_name="+",
    )

    objects = StudentAssignCampusQuerySet.as_manager()

    class Meta:
        app_label = "profiles"
        ordering = ["-start_date"]
        verbose_name = _("Student Campus Assignment")
        verbose_name_plural = _("Student Campus Assignments")
        constraints = [
            ExclusionConstraint(
                name="no_overlapping_campus_assignment",
                expressions=[
                    ("student", "="),
                    (models.Func("start_date", "end_date", function="DATERANGE", output_field=DateRangeField()), "&&"),
                ], condition=models.Q(history_decision__isnull=True),
            ),
            models.UniqueConstraint(
                fields=["student", "academic_year"],
                condition=models.Q(status="ACTIVE"),
                name="one_active_campus_per_student_per_year",
            ),

            models.CheckConstraint(
                condition=(
                    models.Q(
                        status="ACTIVE",
                        end_date__isnull=True,
                    )
                    | models.Q(
                        status__in=["ENDED", "TRANSFERRED"],
                        end_date__isnull=False,
                    )
                ),
                name="campus_placement_status_end_date_consistency",
            ),

            models.CheckConstraint(
                condition=(
                    models.Q(end_date__isnull=True)
                    | models.Q(
                        end_date__gt=models.F("start_date"),
                    )
                ),
                name="campus_placement_valid_end_date",
            ),
        ]
        indexes = [
            models.Index(fields=["student", "status"]),
            models.Index(fields=["campus", "status"]),
        ]

    def clean(self) -> None:
        """Validate campus placement dates and lifecycle consistency."""
        super().clean()

        errors = {}
        status = self.AssignmentStatus

        if self.status == status.ACTIVE:
            if self.end_date is not None:
                errors["end_date"] = _(
                    "An active campus placement cannot have an end date."
                )

        elif self.status in {status.ENDED, status.TRANSFERRED}:
            if self.end_date is None:
                errors["end_date"] = _(
                    "An ended or transferred campus placement "
                    "must have an end date."
                )

        if (
            self.start_date
            and self.end_date
            and self.end_date <= self.start_date
        ):
            errors["end_date"] = _(
                "Assignment end date must be after "
                "the assignment start date."
            )

        if errors:
            raise ValidationError(errors)
        
    def __str__(self) -> str:
        return f"{self.student.student_id} | {self.campus.name}"
