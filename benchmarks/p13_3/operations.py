"""Measure import service and three one-student allocation service workloads."""
from collections import Counter
from time import perf_counter
from zoneinfo import ZoneInfo

from roster import DAY
from django.utils import timezone

from roster import Building, Staff, Student, User, connection, django, json, transaction
from argparse import ArgumentParser
from pathlib import Path

from apps.assignments.models import AllocationRequest, Assignment
from apps.assignments.services.allocation_service import AllocationService
from apps.assignments.views.allocation_choices import compatible_allocation_rooms, rank_recommendations
from apps.core.models.gender_model import Gender
from apps.profiles.bulk_import.service import ProfilesImportService
from apps.profiles.bulk_import.tabular import ImportRow


def measure(operation):
    sql_ms = []
    def monitor(execute, sql, params, many, context):
        start = perf_counter()
        try:
            return execute(sql, params, many, context)
        finally:
            sql_ms.append((perf_counter() - start) * 1000)

    start = perf_counter()
    with connection.execute_wrapper(monitor):
        result = operation()
    return {"elapsed_ms": (perf_counter() - start) * 1000, "sql_client_ms": sum(sql_ms),
            "queries": len(sql_ms), **result}


def import_rows(actor, size, prefix, gender):
    rows = [
        ImportRow(index + 2, {
            "student_id": f"I{prefix}{index:05}", "first_name": "Fictional", "last_name": "Import",
            "date_of_birth": "2003-01-01", "gender_id": str(gender.pk), "nationality": "LR",
        })
        for index in range(size)
    ]
    outcomes = ProfilesImportService.run(actor=actor, kind="students", rows=rows)
    return {"outcomes": dict(Counter(row.status for row in outcomes))}


def reserve(building, actor, student, bed, method, day):
    settings = dict(actor=actor, students=[student], building=building, allow_partial=False, notes="",
                    expected_check_in=day, expected_check_out=None, check_in_deadline=day, grace_period_days=2)
    if method == "AUTOMATIC":
        AllocationService.execute_automatic(**settings)
    else:
        if method == "RECOMMENDED":
            candidates = compatible_allocation_rooms(building, {"M": [student.pk]}, False)
            candidates = rank_recommendations(candidates, None, None, None)
            bed = candidates.first().allocation_beds[0]
        AllocationService.finalize_selected_allocation(
            strategy=method, selected_beds_by_student={student.pk: bed.pk}, **settings,
        )
    assignment = Assignment.objects.get(student=student)
    return {"reservations": 1, "exact_selection_preserved": method == "AUTOMATIC" or assignment.bed_id == bed.pk}


def main():
    parser = ArgumentParser()
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--repeats", type=int, default=5)
    parser.add_argument("--import-sizes", nargs="+", type=int, default=[25, 100, 300])
    args = parser.parse_args()
    if args.repeats < 1 or min(args.import_sizes) < 1:
        parser.error("sizes and repeats must be positive")

    actor = User.objects.get(email="bench-admin@example.test")
    gender = Gender.objects.get(code="M")
    building = Building.objects.get(code="BENCH0")
    student = Student.objects.get(student_id="B0X0000000")
    manager = Staff.objects.select_related("user").get(staff_id="BENCH0").user
    from apps.accommodations.models import Bed
    bed = Bed.objects.for_building(building).order_by("pk").first()
    day = max(DAY, timezone.localdate(timezone=ZoneInfo(building.campus.timezone)))
    results = {"django": django.get_version(), "day": day.isoformat(), "import": [], "allocation": []}
    for repeat in range(args.repeats + 1):
        for method in AllocationRequest.AllocationStrategy.values:
            with transaction.atomic():
                measured = measure(lambda: reserve(building, manager, student, bed, method, day))
                transaction.set_rollback(True)
            rolled_back = not Assignment.objects.filter(student=student).exists()
            results["allocation"].append({"method": method, "repeat": repeat, "warmup": repeat == 0,
                                          "fixture_rollback_verified": rolled_back, **measured})
        for size in args.import_sizes:
            with transaction.atomic():
                measured = measure(lambda: import_rows(actor, size, "ST", gender))
                transaction.set_rollback(True)
            results["import"].append({"rows": size, "repeat": repeat, "warmup": repeat == 0, **measured})
        args.output.write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
