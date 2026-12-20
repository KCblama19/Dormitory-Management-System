from django.core.exceptions import ValidationError
from django.db import models
from django.db.models.functions import Lower
from django.utils.translation import gettext_lazy as _

from apps.core.abstract_models.timestamp_models import TimeStampModel
from apps.profiles.student.models.managers.academicYearQuerySet import (
    AcademicYearQueryset,
)


class AcademicYear(TimeStampModel):
    """Define an academic calendar period and track the current year."""

    name = models.CharField(
        _("Academic year"),
        max_length=20,
        unique=True,
        help_text=_("Academic year name (e.g., '2026/2027')."),
    )
    start_date = models.DateField(_("Start date"))
    end_date = models.DateField(_("End date"))
    is_current = models.BooleanField(_("Current academic year"), default=False)
    is_active = models.BooleanField(default=True)

    objects = AcademicYearQueryset.as_manager()

    class Meta:
        app_label = "profiles"
        ordering = ["-start_date"]
        verbose_name = _("Academic Year")
        verbose_name_plural = _("Academic Years")
        constraints = [
            models.UniqueConstraint(Lower("name"), name="profiles_academic_year_name_ci"),
            models.UniqueConstraint(
                fields=["is_current"],
                condition=models.Q(is_current=True),
                name="only_one_current_academic_year",
            ),
        ]

    def clean(self) -> None:
        """Validate the date range once both dates are available."""
        super().clean()
        if self.start_date and self.end_date and self.end_date <= self.start_date:
            raise ValidationError(
                {"end_date": _("Academic year end date must be after the start date.")}
            )

    def __str__(self) -> str:
        return self.name
