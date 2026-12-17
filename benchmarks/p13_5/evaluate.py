"""Seed and verify a synthetic recovery database with production settings."""

import argparse
import csv
import hashlib
import json
import os
import platform
import re
from datetime import timedelta
from io import StringIO
from time import monotonic

import django
from django.core.management import call_command
from django.db import connection, transaction
from django.urls import reverse
from django.utils import timezone
from psycopg import sql


def seed(size):
    from django.contrib.admin.models import CHANGE, LogEntry
    from apps.assignments.tests import LifecycleFixtures, make_student
    from apps.assignments.services.assignment_service import AssignmentService
    from apps.assignments.services.transfer_service import TransferService
    from apps.bookings.services.booking_service import BookingService
    from apps.bookings.services.roommate_group_service import save_roommate_group
    from apps.bookings.models import BookingPeriod
    from apps.profiles.bulk_import.execution import process_next_row
    from apps.profiles.bulk_import.models import ImportUpload
    from apps.profiles.tests.test_profile_import_workflow import confirm, stage
    from apps.accommodations.services.room_service import RoomService

    fixtures = LifecycleFixtures()
    fixtures.make_lifecycle_fixtures()
    # Persist a historical assignment alongside the active source of a transfer.
    historical = fixtures.reserve()
    AssignmentService.cancel_reservation(actor=fixtures.manager, assignment=historical, reason="Fictional cancellation")
    source = fixtures.occupied()
    transfer = fixtures.transfer(source)
    TransferService.approve_transfer(actor=fixtures.manager, transfer_request=transfer, approved_move_date=fixtures.day)

    room = RoomService.create_room(actor=fixtures.admin, floor=fixtures.floor)
    students = [
        make_student(f"DR{i:04}", fixtures.building.campus, fixtures.year,
                     building=fixtures.building, actor=fixtures.admin)
        for i in range(size)
    ]
    organizer, invitee = students[:2]
    group = save_roommate_group(
        actor=organizer.user, name="Recovery group", roommate_numbers={invitee.student_id},
    )
    now = timezone.now()
    period = BookingPeriod.objects.create(
        building=fixtures.building, name="Recovery period",
        opens_at=now - timedelta(hours=1), closes_at=now + timedelta(days=3),
    )
    selected = dict(zip([organizer.pk, invitee.pk], room.beds.order_by("position").values_list("pk", flat=True)))
    group_booking = BookingService.submit_group(
        actor=organizer.user, room_id=room.pk, period_id=period.pk, planned_check_in=fixtures.day,
        group_id=group.pk, expected_student_ids=list(selected), beds_by_student=selected,
    )
    BookingService.respond_to_group_invitation(actor=invitee.user, booking_id=group_booking.pk, accept=True)
    solo_room = RoomService.create_room(actor=fixtures.admin, floor=fixtures.floor)
    solo = BookingService.submit_solo(
        actor=students[2].user, room_id=solo_room.pk, period_id=period.pk,
        planned_check_in=fixtures.day, bed_id=solo_room.beds.get(position=2).pk,
    )
    BookingService.approve_solo(actor=fixtures.manager, booking_id=solo.pk, check_in_deadline=fixtures.day)
    LogEntry.objects.log_actions(
        fixtures.admin.pk, [fixtures.building], CHANGE, "Synthetic infrastructure review",
    )

    roster = (
        b"student_id,first_name,last_name,date_of_birth,gender,nationality,account_email\n"
        b"DRI0001,Fictional,Resident,2004-01-01,M,GH,dri1@example.test\n"
        b"DRI0002,Fictional,Resident,2004-01-01,M,GH,dri2@example.test\n"
    )
    batch = stage(fixtures.admin, roster)
    confirm(fixtures.admin, batch)
    assert process_next_row(batch.pk, fixtures.admin)
    ImportUpload.objects.create(
        owner=fixtures.admin, filename="fictional.csv", content=roster,
        configuration={}, expires_at=now + timedelta(days=1),
    )
    for user in (fixtures.manager, fixtures.staff, organizer.user):
        user.set_password("OnlyTestFixtures!")
        user.save(update_fields=["password"])


def snapshot():
    """Fingerprint complete rows in a database-independent order. Export no rows."""
    result = {}
    with connection.cursor() as cursor:
        cursor.execute("SELECT tablename FROM pg_tables WHERE schemaname = 'public' ORDER BY tablename")
        tables = [row[0] for row in cursor.fetchall()]
        for table in tables:
            digest = hashlib.sha256()
            count = 0
            query = sql.SQL(
                'COPY (SELECT row_to_json(t)::text FROM {} t ORDER BY row_to_json(t)::text COLLATE "C") TO STDOUT'
            ).format(sql.Identifier("public", table))
            with cursor.cursor.copy(query) as copy:
                for row in copy:
                    count += 1
                    digest.update(row)
            result[table] = {"count": count, "sha256": digest.hexdigest()}
        cursor.execute(
            "SELECT conname FROM pg_constraint WHERE contype = 'f' AND NOT convalidated "
            "AND connamespace = 'public'::regnamespace"
        )
        assert cursor.fetchall() == []
    return result


def verify():
    from django.test import Client
    from apps.assignments.models import Assignment
    from apps.bookings.models import BookingHold, BookingRequest
    from apps.profiles.bulk_import.models import ImportBatch, ImportCredential, ImportUpload

    booking = BookingRequest.objects.get(status=BookingRequest.Status.APPROVED)
    assignment = Assignment.objects.get(allocation_member__allocation_request__booking_request=booking)
    assert assignment.bed_id == booking.participants.get().selected_bed_id
    assert assignment.status == Assignment.Status.RESERVED
    assert BookingHold.objects.filter(closed_at__isnull=True).count() == 2
    assert Assignment.objects.filter(status=Assignment.Status.CHECKED_IN).count() == 1
    assert Assignment.objects.filter(transfer_request__isnull=False, status=Assignment.Status.RESERVED).count() == 1
    batch = ImportBatch.objects.get()
    assert batch.processed_rows == 1
    assert bytes(ImportUpload.objects.get().content).startswith(b"student_id,")
    assert ImportCredential.objects.filter(row__batch=batch).count() == 1
    password = "OnlyTestFixtures!"
    users = {
        "admin": "lifecycle@example.test",
        "manager": "LIFEMGR",
        "staff": "LIFEWORK",
        "student": "DR0000",
    }
    private = reverse("profiles:import-detail", args=[batch.pk])
    receipt = reverse("profiles:import-credentials", args=[batch.pk])
    host = os.environ["DJANGO_ALLOWED_HOSTS"]
    login = reverse("accounts:login")
    for role, identifier in users.items():
        client = Client(enforce_csrf_checks=True, HTTP_HOST=host)
        assert client.get(login, secure=True).status_code == 200
        token = client.cookies["csrftoken"].value
        signed_in = client.post(
            login, {"identifier": identifier, "password": password, "csrfmiddlewaretoken": token},
            secure=True, HTTP_REFERER=f"https://{host}{login}",
        )
        assert signed_in.status_code == 302 and signed_in.url == reverse("accounts:dashboard"), role
        assert signed_in.cookies["sessionid"]["secure"]
        assert client.get(reverse("accounts:dashboard"), secure=True).status_code == 200, role
        detail = client.get(private, secure=True)
        protected = client.post(
            receipt, {"password": "invalid-fixture-password"}, secure=True,
            HTTP_REFERER=f"https://{host}{private}", HTTP_X_CSRFTOKEN=client.cookies["csrftoken"].value,
        )
        if role == "admin":
            assert detail.status_code == 200
            assert protected.status_code == 409
        else:
            assert detail.status_code in {302, 403, 404}
            assert protected.status_code in {302, 403, 404}
    client = Client(HTTP_HOST=host)
    assert client.get(receipt, secure=True).status_code == 403
    assert client.get("/media/fictional.csv", secure=True).status_code == 404
    return {"authenticated_roles": list(users), "booking_assignment_and_transfer": "passed",
            "artifact_permissions": "passed", "interrupted_batch": str(batch.pk)}


def verify_credential_and_activation(batch):
    from django.test import Client

    host = os.environ["DJANGO_ALLOWED_HOSTS"]
    admin = Client(HTTP_HOST=host)
    admin.force_login(batch.created_by)
    report = admin.get(reverse("profiles:import-report", args=[batch.pk, "summary"]), secure=True)
    assert report.status_code == 200 and b"DRI0001" in report.content
    receipt = admin.post(reverse("profiles:import-credentials", args=[batch.pk]),
                         {"password": "OnlyTestFixtures!"}, secure=True)
    assert receipt.status_code == 200
    rows = csv.DictReader(receipt.content.decode("utf-8-sig").splitlines())
    credential = next(row for row in rows if row["institutional_id"] == "DRI0001")
    password = "Rehearsal-Account-Claim-712!"
    steps = (
        ("verify-credentials", {"identifier": "DRI0001", "temp_password": credential["temporary_password"]}, "verify-dob"),
        ("verify-dob", {"date_of_birth": "2004-01-01"}, "update-password"),
        ("update-password", {"new_password": password, "confirm_password": password}, "login"),
        ("login", {"identifier": "DRI0001", "password": password}, "dashboard"),
    )
    client = Client(HTTP_HOST=host)
    for step, payload, next_step in steps:
        response = client.post(reverse(f"accounts:{step}"), payload, secure=True)
        assert response.status_code == 302 and response.url == reverse(f"accounts:{next_step}"), step
    return "protected report, credential decryption, claim and sign-in passed"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("seed", "snapshot", "verify", "worker-proof", "startup"))
    parser.add_argument("--size", type=int, default=8)
    args = parser.parse_args()
    if (
        os.environ.get("DJANGO_ENVIRONMENT") != "production"
        or os.environ.get("DB_HOST") != "127.0.0.1"
        or os.environ.get("DB_PORT", "5432") == "5432"
        or not re.fullmatch(r"(?:restore_)?p135_[a-z0-9_]+", os.environ.get("DB_NAME", ""))
        or not re.fullmatch(r"[a-z0-9-]+\.example\.test", os.environ.get("DJANGO_ALLOWED_HOSTS", ""))
    ):
        parser.error("Use a dedicated loopback cluster, nondefault port, .example.test host and p135_ database names.")
    os.environ["DJANGO_SETTINGS_MODULE"] = "config.settings"
    if args.action == "startup":
        started = monotonic()
        from config.wsgi import application
        from django.test import Client

        assert callable(application)
        startup_seconds = round(monotonic() - started, 4)
        response = Client(HTTP_HOST=os.environ["DJANGO_ALLOWED_HOSTS"]).get("/health/ready/", secure=True)
        print(json.dumps({"startup_seconds": startup_seconds, "readiness_http": response.status_code}))
        return
    django.setup()
    if args.action == "seed":
        from apps.university.models import University

        with transaction.atomic():
            assert args.size >= 3 and not University.objects.exists()
            seed(args.size)
    elif args.action == "snapshot":
        print(json.dumps(snapshot(), indent=2, sort_keys=True))
    elif args.action == "verify":
        print(json.dumps(verify(), indent=2))
    elif args.action == "worker-proof":
        from apps.profiles.bulk_import.models import ImportBatch, ImportCredential
        from apps.profiles.models import Student

        batch = ImportBatch.objects.get()
        assert batch.processed_rows == 1 and batch.status == ImportBatch.Status.PROCESSING
        started = monotonic()
        call_command("process_profile_imports", batch=batch.pk, stdout=StringIO())
        batch.refresh_from_db()
        assert batch.status == ImportBatch.Status.COMPLETED and batch.processed_rows == 2
        assert ImportCredential.objects.filter(row__batch=batch).count() == 2
        assert Student.objects.filter(student_id__in=["DRI0001", "DRI0002"]).count() == 2
        seconds = round(monotonic() - started, 4)
        activation = verify_credential_and_activation(batch)
        print(json.dumps({"worker_seconds": seconds, "processed_rows": 2, "credential_and_activation": activation,
                          "duplicates": 0, "platform": platform.platform(), "django": django.get_version()}))


if __name__ == "__main__":
    main()
