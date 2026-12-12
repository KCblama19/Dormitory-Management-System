from django.core.exceptions import ValidationError
from django.conf import settings
from django.db import models
from django.utils.translation import gettext_lazy as _

from apps.core.abstract_models.timestamp_models import TimeStampModel
from apps.profiles.student.models.managers.enrollmentQuerySet import EnrollmentQuerySet
from apps.profiles.student.models.program import Program


class StudentEnrollment(TimeStampModel):
    """
    Record a student's continuous participation in an academic program.

    The academic year identifies the original enrollment cohort rather
    than determining when the enrollment expires.

    Academic progression is recorded separately. An enrollment remains
    effective until an authorized lifecycle operation changes its status.
    """

    class EnrollmentStatus(models.TextChoices):
        ACTIVE = "ACTIVE", _("Active")
        COMPLETED = "COMPLETED", _("Completed")
        WITHDRAWN = "WITHDRAWN", _("Withdrawn")
        SUSPENDED = "SUSPENDED", _("Suspended")
        DEFERRED = "DEFERRED", _("Deferred")

    student = models.ForeignKey(
        "profiles.Student",
        on_delete=models.PROTECT,
        related_name="enrollments",
    )
    program = models.ForeignKey(
        "profiles.Program",
        on_delete=models.PROTECT,
        related_name="student_enrollments",
    )
    academic_year = models.ForeignKey(
        "profiles.AcademicYear",
        on_delete=models.PROTECT,
        related_name="student_enrollments",
    )
    is_primary = models.BooleanField(
        _("Primary enrollment"),
        default=True,
        help_text=_("Identifies whether this is the student's primary academic program."),
    )
    year_of_study = models.PositiveSmallIntegerField(
        _("Year of study"),
        blank=True,
        null=True,
        help_text=_(
            "Academic year within the student's program. "
            "Not applicable to every type of program."
        ),
    )
    enrollment_status = models.CharField(
        _("Enrollment status"),
        max_length=20,
        choices=EnrollmentStatus,
        default=EnrollmentStatus.ACTIVE,
    )
    start_date = models.DateField(_("Enrollment start date"))
    end_date = models.DateField(_("Enrollment end date"), blank=True, null=True)
    expected_graduation_date = models.DateField(
        _("Expected graduation date"), blank=True, null=True
    )

    history_decision = models.OneToOneField(
        "profiles.AcademicHistoryReview", on_delete=models.PROTECT, null=True, blank=True,
        editable=False, related_name="+",
    )

    objects = EnrollmentQuerySet.as_manager()

    class Meta:
        app_label = "profiles"
        ordering = ["-start_date"]
        verbose_name = _("Student Enrollment")
        verbose_name_plural = _("Student Enrollments")
        constraints = [
            models.UniqueConstraint(
                fields=["student"],
                condition=models.Q(enrollment_status="ACTIVE", is_primary=True, history_decision__isnull=True),
                name="one_continuous_primary_enrollment",
            ),
            models.CheckConstraint(
                condition=models.Q(year_of_study__gte=1),
                name="year_of_study_must_be_positive",
            ),
                        models.CheckConstraint(
                condition=(
                    models.Q(
                        enrollment_status__in=[
                            "ACTIVE",
                            "SUSPENDED",
                            "DEFERRED",
                        ],
                        end_date__isnull=True,
                    )
                    | models.Q(
                        enrollment_status__in=[
                            "COMPLETED",
                            "WITHDRAWN",
                        ],
                        end_date__isnull=False,
                    )
                ),
                name="enrollment_status_end_date_consistency",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(is_primary=False)
                    | models.Q(enrollment_status="ACTIVE")
                ),
                name="enrollment_primary_requires_active",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(end_date__isnull=True)
                    | models.Q(end_date__gt=models.F("start_date"))
                ),
                name="enrollment_valid_end_date",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(expected_graduation_date__isnull=True)
                    | models.Q(
                        expected_graduation_date__gt=models.F("start_date"),
                    )
                ),
                name="enrollment_valid_graduation_date",
            ),
        ]

    def clean(self) -> None:
        """Validate dates and academic rules after field validation."""
        super().clean()
        errors = {}
        
        closed_statuses = {
            self.EnrollmentStatus.COMPLETED,
            self.EnrollmentStatus.WITHDRAWN,
        }

        if self.enrollment_status in closed_statuses:
            if self.end_date is None:
                errors["end_date"] = _(
                    "Completed and withdrawn enrollments require "
                    "an actual end date."
                )

        elif self.end_date is not None:
            errors["end_date"] = _(
                "Only completed or withdrawn enrollments may "
                "have an actual end date."
            )

        if self.start_date and self.end_date and self.end_date <= self.start_date:
            errors["end_date"] = _("Enrollment end date must be after the enrollment start date.")

        if (
            self.start_date
            and self.expected_graduation_date
            and self.expected_graduation_date <= self.start_date
        ):
            errors["expected_graduation_date"] = _(
                "Expected graduation date must be after the enrollment start date."
            )

        if self.year_of_study is not None and self.program_id is not None:
            try:
                program = self.program
            except Program.DoesNotExist:
                # The program field reports an invalid selection itself.
                program = None
            if program is not None and program.program_type == Program.ProgramType.LANGUAGE:
                errors["year_of_study"] = _("Leave the year of study blank for language programs.")

        if self.is_primary and self.enrollment_status != self.EnrollmentStatus.ACTIVE:
            errors["is_primary"] = _("Only an active enrollment can be marked as primary.")

        if errors:
            raise ValidationError(errors)

    def __str__(self) -> str:
        return f"{self.student.student_id} | {self.program.code} | {self.academic_year}"


class EnrollmentProgression(models.Model):
    enrollment = models.ForeignKey(StudentEnrollment, on_delete=models.PROTECT, related_name="progressions")
    academic_year = models.ForeignKey("profiles.AcademicYear", on_delete=models.PROTECT)
    effective_date = models.DateField()
    previous_year_of_study = models.PositiveSmallIntegerField(null=True)
    year_of_study = models.PositiveSmallIntegerField(null=True)
    recorded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    recorded_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        app_label = "profiles"
        constraints = [models.UniqueConstraint(fields=["enrollment", "effective_date"], name="unique_progression_date")]


class EnrollmentProgramChange(models.Model):
    enrollment = models.ForeignKey(StudentEnrollment, on_delete=models.PROTECT, related_name="program_changes")
    previous_program = models.ForeignKey(Program, on_delete=models.PROTECT, related_name="+")
    program = models.ForeignKey(Program, on_delete=models.PROTECT, related_name="+")
    recorded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    recorded_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        app_label = "profiles"
