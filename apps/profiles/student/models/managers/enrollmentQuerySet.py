from django.db import models
from django.utils import timezone


class EnrollmentQuerySet(models.QuerySet):
    """Reusable queries for student enrollment records."""

    def active(self):
        return self.filter(enrollment_status="ACTIVE")

    def completed(self):
        return self.filter(enrollment_status="COMPLETED")

    def withdrawn(self):
        return self.filter(enrollment_status="WITHDRAWN")

    def suspended(self):
        return self.filter(enrollment_status="SUSPENDED")

    def deferred(self):
        return self.filter(enrollment_status="DEFERRED")

    def primary(self):
        return self.filter(is_primary=True)

    def primary_active(self):
        """Return enrollments that are both active and primary."""
        return self.active().primary()

    def effective_primary(self, day=None):
        """
        Return the authoritative primary enrollment effective on a given date.

        Reviewed annual records remain available for historical reporting
        but no longer represent independent operational enrollments.
        """
        day = day or timezone.localdate()

        candidates = (
            self.model.objects
            .primary_active()
            .filter(
                history_decision__isnull=True,
                start_date__lte=day,
            )
        )

        competing = candidates.filter(
            student_id=models.OuterRef("student_id"),
        ).exclude(
            pk=models.OuterRef("pk"),
        )

        # Fail closed when unresolved records make the primary
        # enrollment ambiguous.
        return self.filter(
            pk__in=candidates.values("pk"),
        ).filter(
            ~models.Exists(competing),
        )

    def for_student(self, student):
        student_id = getattr(student, "pk", student)
        return self.filter(student_id=student_id)

    def for_academic_year(self, academic_year):
        academic_year_id = getattr(academic_year, "pk", academic_year)
        return self.filter(academic_year_id=academic_year_id)

    def for_program(self, program):
        program_id = getattr(program, "pk", program)
        return self.filter(program_id=program_id)

    def search(self, term: str):
        """
        Search academic records by student identity or program.

        Every search word must match at least one searchable field.
        This supports full names and multi-word program names without
        requiring the complete phrase to exist in one database column.
        """
        enrollments = self

        for word in term.split():
            enrollments = enrollments.filter(
                models.Q(student__student_id__icontains=word)
                | models.Q(student__first_name__icontains=word)
                | models.Q(student__middle_name__icontains=word)
                | models.Q(student__last_name__icontains=word)
                | models.Q(program__name__icontains=word)
                | models.Q(program__code__icontains=word)
            )

        return enrollments
