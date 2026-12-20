"""Measure directory history growth at fixed student cardinality."""
from argparse import ArgumentParser
from datetime import date, timedelta
from pathlib import Path

from roster import (
    Building, Campus, Client, StudentAssignCampus, StudentBuildingPlacement, User, connection, json, reverse, sample, transaction,
)


def run(history_levels, repeats):
    admin = User.objects.get(email="bench-admin@example.test")
    client = Client()
    client.force_login(admin)
    active = list(StudentAssignCampus.objects.filter(end_date__isnull=True).values_list("student_id", "campus_id"))
    building = Building.objects.get(code="BENCH0")
    floor = building.floors.first()
    room = floor.rooms.first()
    routes = [
        ("student_directory", "profiles:student-list", (), {"placement": "placed"}),
        ("campus_history_directory", "profiles:campus-assignment-list", (), {"status": "ENDED"}),
        ("campus_detail", "accommodation:campus-detail", (building.campus_id,), {}),
        ("building_detail", "accommodation:building-detail", (building.pk,), {}),
        ("floor_detail", "accommodation:floor-detail", (floor.pk,), {}),
        ("room_detail", "accommodation:room-detail", (room.pk,), {}),
        ("staff_directory", "profiles:staff-list", (), {}),
        ("assignment_directory", "assignments:assignment-list", (), {}),
        ("admin_dashboard", "accounts:dashboard", (), {}),
    ]
    observations = []
    with transaction.atomic():
        # Keep current authorizations effective during the directory replay.
        Campus.objects.filter(timezone="").update(timezone="Africa/Monrovia")
        start_date = date(2026, 8, 1)
        StudentAssignCampus.objects.filter(end_date__isnull=True).update(start_date=start_date)
        StudentBuildingPlacement.objects.filter(end_date__isnull=True).update(start_date=start_date)
        for level in history_levels:
            with transaction.atomic():
                extra = []
                for index in range(level):
                    start = date(2020, 1, 1) - timedelta(days=365 * index)
                    extra.extend(StudentAssignCampus(
                        student_id=student, campus_id=campus, status=StudentAssignCampus.AssignmentStatus.ENDED,
                        start_date=start, end_date=start + timedelta(days=150),
                    ) for student, campus in active)
                StudentAssignCampus.objects.bulk_create(extra, batch_size=500)
                historical = StudentAssignCampus.objects.filter(end_date__isnull=False).count()
                with connection.cursor() as cursor:
                    cursor.execute("ANALYZE profiles_studentassigncampus")
                for scenario, route, ids, values in routes:
                    url = reverse(route, args=ids)
                    if scenario in {"student_directory", "campus_history_directory"}:
                        probe = client.get(url, values)
                        paginator = probe.context_data["paginator"]
                        expected = len(active) if scenario == "student_directory" else historical
                        if probe.status_code != 200 or paginator.count != expected:
                            raise RuntimeError(f"{scenario}: expected {expected} directory results")
                    for repeat in range(repeats + 1):
                        observations.append({"scenario": scenario, "students": len(active), "history_rows": historical,
                                             "repeat": repeat, "warmup": repeat == 0, **sample(client, url, values)})
                transaction.set_rollback(True)
        transaction.set_rollback(True)
    return observations


def main():
    parser = ArgumentParser()
    parser.add_argument("--history-per-student", nargs="+", type=int, default=[0, 1, 3])
    parser.add_argument("--repeats", type=int, default=5)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.repeats < 1 or min(args.history_per_student) < 0:
        parser.error("repeats must be positive and history levels nonnegative")
    data = run(args.history_per_student, args.repeats)
    args.output.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
