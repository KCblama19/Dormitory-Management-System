from django.db import models
from django.db.models.functions import Cast, Now

class StudentAssignCampusQuerySet(models.QuerySet):
    """
    Reusable queries for Student assignment
    operations.
    """

    def active(self):
        return self.filter(
            status="ACTIVE",
        )

    def ended(self):
        return self.filter(
            status="ENDED",
        )

    def transferred(self):
        return self.filter(
            status="TRANSFERRED",
        )

    def for_student(self, student):
        student_id = getattr(student, "pk", student)

        return self.filter(
            student_id=student_id,
        )

    def for_campus(self, campus):
        campus_id = getattr(campus, "pk", campus)

        return self.filter(
            campus_id=campus_id,
        )

    def for_academic_year(self, academic_year):
        academic_year_id = getattr(academic_year, "pk", academic_year)

        return self.filter(
            academic_year_id=academic_year_id,
        )

    def covering_date(self, day=None):
        """
        Return authoritative campus placements covering a calendar date.

        Placement intervals are start-inclusive and end-exclusive.
        Reviewed annual records are excluded from operational decisions
        without being removed from institutional history.
        """
        if day is None:
            day = Cast(
                models.Func(
                    "campus__timezone",
                    Now(),
                    function="timezone",
                ),
                models.DateField(),
            )

        interval = (
            models.Q(
                start_date__lte=day,
                history_decision__isnull=True,
            )
            & (
                models.Q(end_date__isnull=True)
                | models.Q(end_date__gt=day)
            )
        )

        competitors = (
            self.model.objects
            .filter(
                interval,
                student_id=models.OuterRef("student_id"),
            )
            .exclude(pk=models.OuterRef("pk"))
        )

        # Do not arbitrarily select one placement when overlapping
        # authoritative records exist.
        return self.filter(interval).filter(
            ~models.Exists(competitors),
        )

    def current(self):
        """
        Return active campus assignments.

        The service layer remains responsible for deciding whether
        an assignment is allowed to become active.
        """
        return self.active()
    
    def search(self, term: str):
        """
        Search campus placements by student identity or campus.

        Each search word must match at least one searchable field.
        This supports full student names, campus names and combined
        searches such as a student name followed by a campus code.
        """
        placements = self

        for word in term.split():
            placements = placements.filter(
                models.Q(student__student_id__icontains=word)
                | models.Q(student__first_name__icontains=word)
                | models.Q(student__middle_name__icontains=word)
                | models.Q(student__last_name__icontains=word)
                | models.Q(campus__name__icontains=word)
                | models.Q(campus__code__icontains=word)
            )

        return placements
