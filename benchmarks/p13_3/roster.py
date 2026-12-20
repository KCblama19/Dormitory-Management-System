"""Measure synthetic allocation rosters through Django and PostgreSQL."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
import json
import os
from pathlib import Path
import platform
import random
from threading import Barrier
from time import perf_counter

import django

os.environ["DJANGO_SETTINGS_MODULE"] = "benchmark_settings"
django.setup()

from django.db import DatabaseError, connection, connections, transaction
from django.db.models import Q
from django.test import Client
from django.urls import reverse

from apps.accommodations.models import Building, Campus, Floor
from apps.accommodations.services.room_service import RoomService
from apps.accommodations.tests import make_hierarchy
from apps.accounts.models import User
from apps.assignments.tests import make_staff, make_student
from apps.assignments.views.allocation_choices import allocation_candidates
from apps.profiles.staff.models.staff_models import Staff
from apps.profiles.student.models.academic_year import AcademicYear
from apps.profiles.student.models.building_placement import StudentBuildingPlacement
from apps.profiles.student.models.campus_assignment import StudentAssignCampus
from apps.profiles.student.models.student_models import Student

DAY = date(2027, 2, 1)


def seed(sizes, seed_number):
    rng = random.Random(seed_number)
    if Student.objects.exists() or Campus.objects.exists():
        raise SystemExit("Seeding requires a fresh migrated benchmark database.")
    first_floor = make_hierarchy()
    origin = first_floor.building
    university = origin.campus.university
    other = Campus.objects.create(university=university, code="BENCH2", name="Benchmark East", country="LR")
    admin = User.objects.create_superuser(email="bench-admin@example.test", password="Synthetic-Only")
    year = AcademicYear.objects.create(name="Benchmark term", start_date=DAY - timedelta(days=30),
                                       end_date=DAY + timedelta(days=240))
    for number, size in enumerate(sizes):
        campus = origin.campus if number % 2 == 0 else other
        building = Building.objects.create(
            campus=campus, code=f"BENCH{number}", name=f"Benchmark hall {number}", building_number=str(100 + number),
            student_population=Building.StudentPopulation.INTERNATIONAL, gender_policy=Building.GenderPolicy.MIXED,
            max_floors=4, default_bed_configuration=origin.default_bed_configuration,
        )
        make_staff(f"BENCH{number}", building, Staff.Role.BUILDING_MANAGER)
        for floor_no in range(1, 3):
            floor = Floor.objects.create(building=building, floor_number=floor_no, max_rooms_per_floor=20)
            for _ in range(min(20, max(2, size // 30))):
                RoomService.create_room(actor=admin, floor=floor)
        identifiers = list(range(size))
        rng.shuffle(identifiers)
        for index in identifiers:
            student = make_student(f"B{number}X{index:07}", campus, year)
            StudentBuildingPlacement.objects.create(
                campus_placement=student.campus_assignments.get(), building=building,
                start_date=year.start_date, authorized_by=admin, reason="Synthetic benchmark",
            )
            for offset in range(index % 4):
                start = year.start_date - timedelta(days=(offset + 1) * 365)
                placement = StudentAssignCampus.objects.create(
                    student=student, campus=campus, status=StudentAssignCampus.AssignmentStatus.ENDED,
                    start_date=start, end_date=start + timedelta(days=180),
                )
                StudentBuildingPlacement.objects.create(
                    campus_placement=placement, building=building, start_date=start, end_date=placement.end_date,
                    authorized_by=admin, reason="Synthetic history",
                )
    with connection.cursor() as cursor:
        cursor.execute("ANALYZE")


def explain(query, diagnostic):
    sql, parameters = query.sql_with_params()
    try:
        with transaction.atomic(), connection.cursor() as cursor:
            if diagnostic:
                cursor.execute("SET LOCAL enable_nestloop = off")
                cursor.execute("SET LOCAL jit = off")
            cursor.execute("EXPLAIN (ANALYZE, BUFFERS, SETTINGS, FORMAT JSON) " + sql, parameters)
            return {"plan": cursor.fetchone()[0][0]}
    except DatabaseError as error:
        return {"sqlstate": getattr(error.__cause__, "sqlstate", None), "error": type(error).__name__}


def sample(client, url, params):
    elapsed_sql = []
    def measure(execute, sql, params, many, context):
        start = perf_counter()
        try:
            return execute(sql, params, many, context)
        finally:
            elapsed_sql.append((perf_counter() - start) * 1000)

    start = perf_counter()
    try:
        with connection.execute_wrapper(measure):
            response = client.get(url, params)
        result = {"status": response.status_code}
    except DatabaseError as error:
        result = {"sqlstate": getattr(error.__cause__, "sqlstate", None), "error": type(error).__name__}
    return {**result, "latency_ms": (perf_counter() - start) * 1000,
            "queries": len(elapsed_sql), "sql_client_ms": sum(elapsed_sql)}


def request_round(actor, params, clients, samples, warmups):
    url = reverse("assignments:allocation-new")
    ready = Barrier(clients, timeout=180)
    end_warmup = Barrier(clients, timeout=180)
    def worker():
        try:
            client = Client()
            client.force_login(actor)
            ready.wait()
            warmup = [sample(client, url, params) for _ in range(warmups)]
            end_warmup.wait()
            start = perf_counter()
            measured = [sample(client, url, params) for _ in range(samples)]
            return start, perf_counter(), warmup, measured
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=clients) as pool:
        results = [future.result() for future in [pool.submit(worker) for _ in range(clients)]]
    elapsed = max(result[1] for result in results) - min(result[0] for result in results)
    return {"elapsed_s": elapsed, "warmups": [row for worker in results for row in worker[2]],
            "samples": [row for worker in results for row in worker[3]]}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--sizes", nargs="+", type=int, default=[110, 300, 900])
    parser.add_argument("--clients", nargs="+", type=int, default=[1, 2, 4])
    parser.add_argument("--samples", type=int, default=5)
    parser.add_argument("--warmups", type=int, default=1)
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--seed", type=int, default=133)
    parser.add_argument("--create-fixtures", action="store_true")
    parser.add_argument("--revision", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if min(*args.sizes, *args.clients, args.samples, args.repeats) < 1 or args.warmups < 0:
        parser.error("sizes, clients, samples and repeats must be positive, warmups nonnegative")
    if args.create_fixtures:
        with transaction.atomic():
            seed(args.sizes, args.seed)

    with connection.cursor() as cursor:
        names = ["server_version", "jit", "enable_nestloop", "shared_buffers", "work_mem", "max_connections",
                 "transaction_isolation", "statement_timeout", "random_page_cost", "effective_cache_size"]
        cursor.execute("SELECT name, setting, unit FROM pg_settings WHERE name = ANY(%s)", [names])
        settings = {name: {"value": value, "unit": unit} for name, value, unit in cursor.fetchall()}
    result = {
        "revision": args.revision, "seed": args.seed, "day": DAY.isoformat(), "platform": platform.platform(),
        "processor": platform.processor(), "logical_cpus": os.cpu_count(), "python": platform.python_version(),
        "django": django.get_version(), "postgresql": settings, "datasets": [], "plans": [], "rounds": [],
    }

    def save():
        temp = args.output.with_suffix(".tmp")
        temp.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
        temp.replace(args.output)

    for number, size in enumerate(args.sizes):
        building = Building.objects.get(code=f"BENCH{number}")
        actor = Staff.objects.select_related("user").get(staff_id=f"BENCH{number}").user
        students = Student.objects.filter(student_id__startswith=f"B{number}X")
        if students.count() != size:
            raise ValueError("Existing dataset does not match --sizes")
        result["datasets"].append({"students": size, "campus_history_rows": StudentAssignCampus.objects.filter(
            student__in=students, end_date__isnull=False).count(), "floors": 2,
            "beds": min(20, max(2, size // 30)) * 4})
        base = allocation_candidates(building, DAY)
        identifier = f"B{number}X{size - 1:07}"
        search = Q(student_id__iexact=identifier) | Q(first_name__icontains=identifier) | Q(
            middle_name__icontains=identifier) | Q(last_name__icontains=identifier)
        for label, query in (("first_page", base[:50]), ("exact_search", base.filter(search)[:50])):
            for diagnostic in (False, True):
                for repeat in range(args.repeats):
                    result["plans"].append({"students": size, "scenario": label, "diagnostic": diagnostic,
                                            "repeat": repeat, **explain(query.query, diagnostic)})
                    save()
        params = {"building_id": building.pk, "expected_check_in": DAY.isoformat()}
        scenarios = {"first_page": params, "last_page": {**params, "candidate_page": (size + 49) // 50},
                     "exact_search": {**params, "q": identifier}}
        for scenario, values in scenarios.items():
            for clients in args.clients if scenario == "first_page" else [1]:
                for repeat in range(args.repeats):
                    result["rounds"].append({
                        "students": size, "scenario": scenario, "clients": clients, "repeat": repeat,
                        **request_round(actor, values, clients, args.samples, args.warmups),
                    })
                    save()


if __name__ == "__main__":
    main()
