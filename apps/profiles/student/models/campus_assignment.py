from django.core.exceptions import ValidationError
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
        on_delete=models.CASCADE,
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

    objects = StudentAssignCampusQuerySet.as_manager()

    class Meta:
        app_label = "profiles"
        ordering = ["-start_date"]
        verbose_name = _("Student Campus Assignment")
        verbose_name_plural = _("Student Campus Assignments")
        constraints = [
            models.UniqueConstraint(
                fields=["student", "academic_year"],
                condition=models.Q(status="ACTIVE"),
                name="one_active_campus_per_student_per_year",
            ),
        ]
        indexes = [
            models.Index(fields=["student", "status"]),
            models.Index(fields=["campus", "status"]),
        ]

    def clean(self) -> None:
        """Validate the placement date range once both dates are supplied."""
        super().clean()
        if self.start_date and self.end_date and self.end_date <= self.start_date:
            raise ValidationError(
                {"end_date": _("Assignment end date must be after the assignment start date.")}
            )

    def __str__(self) -> str:
        return f"{self.student.student_id} | {self.campus.name}"
