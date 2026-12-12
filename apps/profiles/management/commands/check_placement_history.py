from django.core.management.base import BaseCommand, CommandError
from django.db.models import Count, Exists, OuterRef, Q

from apps.profiles.models import StudentAssignCampus, StudentEnrollment


class Command(BaseCommand):
    help = "Check legacy academic records for conflicts before continuous placement cutover."

    def handle(self, *args, **options):
        duplicate_primaries = (
            StudentEnrollment.objects.filter(is_primary=True, enrollment_status="ACTIVE")
            .values("student_id")
            .annotate(total=Count("pk"))
            .filter(total__gt=1)
        )
        # Order each pair by start and PK so adjacent intervals never conflict,
        # and equal starts are counted even when both records are open-ended.
        earlier = StudentAssignCampus.objects.filter(student_id=OuterRef("student_id")).filter(
            Q(start_date__lt=OuterRef("start_date"))
            | Q(start_date=OuterRef("start_date"), pk__lt=OuterRef("pk"))
        ).filter(Q(end_date__isnull=True) | Q(end_date__gt=OuterRef("start_date")))
        overlaps = StudentAssignCampus.objects.filter(Exists(earlier))
        primary_count = duplicate_primaries.count()
        campus_count = overlaps.values("student_id").distinct().order_by().count()
        self.stdout.write(f"Students with multiple active primary enrollments: {primary_count}")
        self.stdout.write(f"Students with overlapping campus placements: {campus_count}")
        if primary_count or campus_count:
            raise CommandError("Review the conflicting histories before changing operational selectors.")
