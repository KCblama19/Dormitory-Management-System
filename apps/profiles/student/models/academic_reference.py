from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models

from apps.core.abstract_models.timestamp_models import TimeStampModel
from apps.profiles.student.models.program import Program


class StudentAcademicReference(TimeStampModel):
    """Recorded institutional facts independent of a formal enrollment."""

    student = models.OneToOneField(
        "profiles.Student", on_delete=models.PROTECT, related_name="academic_reference",
    )
    program = models.ForeignKey(
        Program, on_delete=models.PROTECT, null=True, blank=True,
        related_name="student_academic_references",
    )
    admission_cohort = models.ForeignKey(
        "profiles.AcademicYear", on_delete=models.PROTECT, null=True, blank=True,
        related_name="student_admission_references",
    )
    year_of_study = models.PositiveSmallIntegerField(null=True, blank=True)
    expected_graduation_date = models.DateField(null=True, blank=True)
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT,
        related_name="updated_student_academic_references",
    )

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=models.Q(year_of_study__isnull=True) | models.Q(year_of_study__gte=1),
                name="academic_reference_positive_study_year",
            ),
        ]

    def clean(self):
        super().clean()
        if self.year_of_study is None or self.program_id is None:
            return
        try:
            program = self.program
        except Program.DoesNotExist:
            return  # Field validation reports an invalid foreign key.
        if program.program_type == Program.ProgramType.LANGUAGE:
            raise ValidationError({"year_of_study": "Leave year of study blank for language programs."})
