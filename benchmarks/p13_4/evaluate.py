"""Reproduce worker faults against an empty disposable PostgreSQL database."""

import json
import os
import subprocess
import sys
from datetime import timedelta
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic, sleep
from unittest.mock import patch
from uuid import UUID

import django
from cryptography.fernet import Fernet

os.environ["DJANGO_SETTINGS_MODULE"] = "benchmarks.p13_4.reliability_settings"
if len(sys.argv) == 1:
    os.environ["PROFILE_IMPORT_CREDENTIAL_KEY"] = Fernet.generate_key().decode()
django.setup()

from django.core.management import call_command
from django.db import connection
from django.utils import timezone

from apps.accommodations.models import Building
from apps.assignments.models import Assignment
from apps.assignments.tests import LifecycleFixtures
from apps.profiles.bulk_import import execution
from apps.profiles.bulk_import.models import ImportBatch, ImportCredential, ImportUpload
from apps.profiles.management.commands import process_profile_imports
from apps.profiles.models import Student
from apps.profiles.tests.test_profile_import_workflow import confirm, stage


def await_fault(marker):
    handle = connection.connection
    marker.with_suffix(".pending").write_text(str(handle.info.backend_pid if handle else 0), encoding="ascii")
    marker.with_suffix(".pending").rename(marker)
    while not marker.with_suffix(".release").exists():
        sleep(0.02)


def child(mode, batch_id, marker):
    if mode == "before_claim":
        original = process_profile_imports.Command._sweep

        def pause(self, *args):
            await_fault(marker)
            return original(self, *args)

        with patch.object(process_profile_imports.Command, "_sweep", pause):
            call_command("process_profile_imports", batch=batch_id)
        return

    original = execution._execute_row
    attempts = 0

    def pause_after_write(*args):
        nonlocal attempts
        result = original(*args)
        attempts += 1
        if attempts == 2:
            await_fault(marker)
        return result

    with patch.object(execution, "_execute_row", pause_after_write):
        call_command("process_profile_imports", batch=batch_id)


def snapshot(batch, ids):
    batch.refresh_from_db()
    students = Student.objects.filter(student_id__in=ids)
    return {
        "status": batch.status, "recorded_rows": batch.processed_rows, "students": students.count(),
        "accounts": students.values("user_id").distinct().count(),
        "duplicates": students.count() - students.values("student_id").distinct().count(),
        "envelopes": ImportCredential.objects.filter(row__batch=batch).count(),
    }


def interrupted_batch(admin, prefix, mode, scratch):
    ids = [f"{prefix}{i}" for i in (1, 2)]
    csv = "student_id,first_name,last_name,date_of_birth,gender,nationality,account_email\n"
    for identifier in ids:
        csv += f"{identifier},Fictional,Resident,2004-01-01,M,GH,{identifier}@example.test\n"
    batch = stage(admin, csv.encode())
    confirm(admin, batch)
    marker = scratch / f"{mode}.pid"
    command = [sys.executable, "-m", "benchmarks.p13_4.evaluate", mode, str(batch.pk), str(marker)]
    with subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE) as worker:
        try:
            for _ in range(500):
                if marker.exists():
                    break
                if worker.poll() is not None:
                    raise RuntimeError(f"The worker exited before reaching {mode}.")
                sleep(0.02)
            else:
                raise TimeoutError(f"The worker did not reach {mode}.")

            before = snapshot(batch, ids)
            contender_ms = None
            expected_rows = 0 if mode == "before_claim" else 1
            if expected_rows:
                started = monotonic()
                call_command("process_profile_imports", batch=batch.pk, stdout=StringIO())
                contender_ms = round((monotonic() - started) * 1000, 2)
                assert snapshot(batch, ids) == before
            assert before["recorded_rows"] == before["envelopes"] == before["students"] == before["accounts"] == expected_rows
            if mode == "disconnect":
                backend_pid = int(marker.read_text(encoding="ascii"))
                with connection.cursor() as cursor:
                    cursor.execute("SELECT pg_terminate_backend(%s)", [backend_pid])
                    assert cursor.fetchone()[0]
                marker.with_suffix(".release").touch()
            else:
                worker.kill()
            worker.communicate(timeout=10)
            assert worker.returncode != 0
            assert snapshot(batch, ids) == before
        finally:
            if worker.poll() is None:
                worker.kill()
                worker.communicate(timeout=10)

    started = monotonic()
    call_command("process_profile_imports", batch=batch.pk, stdout=StringIO())
    recovery_ms = round((monotonic() - started) * 1000, 2)
    final = snapshot(batch, ids)
    assert final == {
        "status": ImportBatch.Status.COMPLETED, "recorded_rows": 2, "students": 2,
        "accounts": 2, "duplicates": 0, "envelopes": 2,
    }
    return batch, {
        "before_failure": before, "final": final, "contender_ms": contender_ms,
        "recovery_ms": recovery_ms, "row_attempts": 2 if mode == "before_claim" else 3,
    }


def maintenance(fixtures, completed):
    active = stage(fixtures.admin)
    confirm(fixtures.admin, active)
    assert execution.process_next_row(active.pk, fixtures.admin)
    expired = timezone.now() - timedelta(days=2)
    ImportBatch.objects.filter(pk=completed.pk).update(completed_at=expired)
    ImportCredential.objects.filter(row__batch__in=[completed, active]).update(expires_at=expired)
    ImportUpload.objects.create(
        owner=fixtures.admin, filename="fictional.csv", content=b"x", configuration={}, expires_at=expired,
    )
    for _ in range(2):
        call_command("run_operational_maintenance", "private-artifacts", stdout=StringIO())
    assert not ImportUpload.objects.exists()
    assert not ImportCredential.objects.filter(row__batch=completed).exists()
    assert ImportCredential.objects.filter(row__batch=active).count() == 1
    assert all(not row.input_data for row in completed.rows.all())
    assert active.rows.get().input_data

    reservation = fixtures.reserve(grace=0)
    future = timezone.now() + timedelta(days=2)
    durations = []
    with patch("django.utils.timezone.now", return_value=future):
        for _ in range(2):
            started = monotonic()
            call_command("run_operational_maintenance", "housing", stdout=StringIO())
            durations.append(round((monotonic() - started) * 1000, 2))
            reservation.refresh_from_db()
            assert reservation.status == Assignment.Status.EXPIRED
            assert reservation.actual_check_in is None
    return {"housing_run_ms": durations, "reservations_expired": 1, "retention_invariants": "passed"}


def main():
    if Building.objects.exists() or ImportBatch.objects.exists():
        raise SystemExit("Use a freshly migrated campusdorm_reliability database.")
    fixtures = LifecycleFixtures()
    fixtures.make_lifecycle_fixtures()
    outcomes = {}
    with TemporaryDirectory(prefix="p134-evaluation-") as directory:
        for prefix, mode in enumerate(("before_claim", "terminate", "disconnect"), start=1):
            last, outcomes[mode] = interrupted_batch(fixtures.admin, f"OPS{prefix}", mode, Path(directory))
    outcomes["maintenance"] = maintenance(fixtures, last)
    print(json.dumps(outcomes, indent=2, sort_keys=True))


if __name__ == "__main__":
    if len(sys.argv) == 1:
        main()
    else:
        _, mode, batch_id, filename = sys.argv
        child(mode, UUID(batch_id), Path(filename))
