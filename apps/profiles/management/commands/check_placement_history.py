import json
from itertools import combinations, groupby
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError
from django.db import connection, transaction
from django.db.models import Count, Exists, OuterRef, Q

from apps.profiles.models import AcademicHistoryReview, StudentAssignCampus, StudentEnrollment


class Command(BaseCommand):
    help = "Check legacy academic records for conflicts before continuous placement cutover."

    def add_arguments(self, parser):
        parser.add_argument("--report", type=Path, help="Create a private JSON report at a new path.")

    def _authoritative_records(
        self,
        queryset,
        *,
        review_field,
        existing_tables,
    ):
        """
        Identify operational academic records for the installed schema.

        Older schemas identify reviewed records through the review
        ledger. Continuous schemas use the direct history reference
        required by PostgreSQL integrity constraints.

        Inconsistent references must never silently exclude records
        from the migration assessment.
        """
        model = queryset.model

        if AcademicHistoryReview._meta.db_table not in existing_tables:
            # The database predates historical reconciliation.
            return queryset

        with connection.cursor() as cursor:
            columns = {
                column.name
                for column in connection.introspection.get_table_description(
                    cursor,
                    model._meta.db_table,
                )
            }

        if "history_decision_id" not in columns:
            # Migrations 0010–0012 support the review ledger but
            # do not yet contain direct operational references.
            return queryset.filter(
                annual_review__isnull=True,
            )

        reviews = AcademicHistoryReview.objects.filter(
            pk=OuterRef("history_decision_id"),
            **{
                f"{review_field}_id": OuterRef("pk"),
            },
        )

        # Inspect all records, including historical ones outside
        # the requested operational queryset.
        records = model.objects.all()

        inconsistent = records.filter(
            history_decision__isnull=False,
        ).filter(
            ~Exists(reviews),
        )

        if inconsistent.exists():
            raise CommandError(
                f"{model._meta.verbose_name_plural} contain "
                "inconsistent historical decision references. "
                "Review the affected records before continuing."
            )

        pending_links = records.filter(
            history_decision__isnull=True,
            annual_review__isnull=False,
        ).count()

        if pending_links:
            self.stdout.write(
                self.style.WARNING(
                    f"{model._meta.verbose_name_plural}: "
                    f"{pending_links} reviewed record(s) "
                    "require operational reference backfill."
                )
            )

        return queryset.filter(
            history_decision__isnull=True,
        )

    @transaction.atomic
    def handle(self, *args, **options):
        if not connection.savepoint_ids:
            with connection.cursor() as cursor:
                cursor.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        existing_tables = set(
            connection.introspection.table_names(),
        )

        enrollments = self._authoritative_records(
            StudentEnrollment.objects.filter(
                is_primary=True,
                enrollment_status="ACTIVE",
            ),
            review_field="enrollment",
            existing_tables=existing_tables,
        )

        campuses = self._authoritative_records(
            StudentAssignCampus.objects.all(),
            review_field="placement",
            existing_tables=existing_tables,
        )
        duplicate_primaries = (
            enrollments
            .values("student_id")
            .annotate(total=Count("pk"))
            .filter(total__gt=1)
        )
        # Order each pair by start and PK so adjacent intervals never conflict,
        # and equal starts are counted even when both records are open-ended.
        earlier = campuses.filter(student_id=OuterRef("student_id")).filter(
            Q(start_date__lt=OuterRef("start_date"))
            | Q(start_date=OuterRef("start_date"), pk__lt=OuterRef("pk"))
        ).filter(Q(end_date__isnull=True) | Q(end_date__gt=OuterRef("start_date")))
        overlaps = campuses.filter(Exists(earlier))
        primary_count = duplicate_primaries.count()
        campus_count = overlaps.values("student_id").distinct().order_by().count()
        self.stdout.write(f"Students with multiple active primary enrollments: {primary_count}")
        self.stdout.write(f"Students with overlapping campus placements: {campus_count}")
        if path := options.get("report"):
            cases = []
            for kind, queryset, ids, relationship, status in (
                ("enrollment", enrollments,
                 duplicate_primaries, "program", "enrollment_status"),
                ("campus", campuses, overlaps, "campus", "status"),
            ):
                rows = queryset.filter(student_id__in=ids.order_by().values("student_id")).order_by(
                    "student_id", "start_date", "pk"
                ).values("student_id", "pk", "start_date", "end_date", status, "academic_year_id",
                         "academic_year__name", f"{relationship}_id", f"{relationship}__name")
                for student_id, records in groupby(rows, key=lambda row: row["student_id"]):
                    for left, right in combinations(records, 2):
                        if left["end_date"] and left["end_date"] <= right["start_date"]:
                            continue
                        same = left[f"{relationship}_id"] == right[f"{relationship}_id"]
                        cases.append({
                            "student_pk": student_id, "kind": kind, "records": [left, right],
                            "assessment": f"Compatible {relationship} history candidate" if same
                                          else f"Conflicting {relationship} relationships",
                            "reason": "Effective intervals overlap for the same relationship." if same
                                      else "Effective intervals overlap for different relationships.",
                            "decision": "Administrator review required",
                        })
            with path.open("x", encoding="utf-8") as output:
                json.dump(cases, output, default=str, indent=2)
        if primary_count or campus_count:
            raise CommandError("Review the conflicting histories before changing operational selectors.")
