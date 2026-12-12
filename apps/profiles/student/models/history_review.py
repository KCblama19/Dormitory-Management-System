from django.conf import settings
from django.db import models


class AcademicHistoryReview(models.Model):
    """An explicit administrator decision linking an annual record to its continuous source."""

    enrollment = models.OneToOneField(
        "profiles.StudentEnrollment", null=True, on_delete=models.PROTECT, related_name="annual_review",
    )
    primary_enrollment = models.ForeignKey(
        "profiles.StudentEnrollment", null=True, on_delete=models.PROTECT, related_name="reviewed_annual_rows",
    )
    placement = models.OneToOneField(
        "profiles.StudentAssignCampus", null=True, on_delete=models.PROTECT, related_name="annual_review",
    )
    primary_placement = models.ForeignKey(
        "profiles.StudentAssignCampus", null=True, on_delete=models.PROTECT, related_name="reviewed_annual_rows",
    )
    evidence = models.JSONField()
    reason = models.CharField(max_length=255)
    reviewer = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    reviewed_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        app_label = "profiles"
        constraints = [
            models.CheckConstraint(
                condition=(
                    models.Q(enrollment__isnull=False, primary_enrollment__isnull=False,
                             placement__isnull=True, primary_placement__isnull=True)
                    & ~models.Q(enrollment=models.F("primary_enrollment"))
                ) | (
                    models.Q(enrollment__isnull=True, primary_enrollment__isnull=True,
                             placement__isnull=False, primary_placement__isnull=False)
                    & ~models.Q(placement=models.F("primary_placement"))
                ),
                name="academic_review_one_distinct_pair",
            ),
        ]
