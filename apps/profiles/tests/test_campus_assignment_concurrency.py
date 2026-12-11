"""
PostgreSQL concurrency regression tests for academic campus placements.

These tests use independent database connections and committed
transactions to verify placement lifecycle integrity, stale-operation
protection and coordination with academic reference configuration.
"""

from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from datetime import timezone as datetime_timezone
from threading import Barrier
from unittest import skipUnless

from django.db import connection, connections, transaction
from django.db.utils import OperationalError
from django.test import TransactionTestCase, override_settings

from apps.accounts.models import User
from apps.accommodations.models import Campus
from apps.accommodations.services.campus_service import CampusService
from apps.core.exceptions import ConflictError, ValidationError
from apps.core.models.gender_model import Gender

from apps.profiles.student.models.academic_year import AcademicYear
from apps.profiles.student.models.campus_assignment import (
    StudentAssignCampus,
)
from apps.profiles.student.models.student_models import Student

from apps.profiles.student.services.academic_year_service import (
    AcademicYearService,
)
from apps.profiles.student.services.campus_assignment_service import (
    CampusAssignmentService,
)

from apps.university.models import University


@skipUnless(
    connection.vendor == "postgresql",
    "Campus placement concurrency tests require PostgreSQL.",
)
@override_settings(USE_TZ=True, TIME_ZONE="UTC")
class CampusPlacementConcurrencyTests(TransactionTestCase):
    """Verify campus placement integrity across real transactions."""

    def setUp(self):
        self.admin = User.objects.create_superuser(
            email="campus-concurrency@example.com",
            password="CampusConcurrencyPassword123!",
        )

        self.other_admin = User.objects.create_superuser(
            email="campus-concurrency2@example.com",
            password="CampusConcurrencyPassword123!",
        )

        self.gender, _ = Gender.objects.get_or_create(
            code="M",
            defaults={"name": "Male"},
        )

        self.student = self.create_student("CAMP001")
        self.other_student = self.create_student("CAMP002")

        self.university = University.objects.create(
            code="UNI",
            name="Test University",
        )

        self.campus = self.create_campus(
            code="MAIN",
            name="Main Campus",
        )

        self.destination = self.create_campus(
            code="SECOND",
            name="Second Campus",
        )

        self.third_campus = self.create_campus(
            code="THIRD",
            name="Third Campus",
        )

        # Keep the year non-current so academic year deactivation
        # can be tested without violating current-year restrictions.
        self.year = AcademicYear.objects.create(
            name="2025/2026",
            start_date=date(2025, 9, 1),
            end_date=date(2026, 8, 31),
            is_active=True,
            is_current=False,
        )

        self.original_arrival = datetime(
            2025, 9, 2, 1, 15, 29,
            tzinfo=datetime_timezone.utc,
        )

        self.transfer_date = date(2025, 10, 1)

        self.status = StudentAssignCampus.AssignmentStatus

    # =========================================================
    # FIXTURE HELPERS
    # =========================================================

    def create_student(self, student_id):
        """Create an independent institutional student identity."""
        user = User.objects.create_student(
            date_of_birth=date(2003, 4, 8),
        )

        return Student.objects.create(
            user=user,
            student_id=student_id,
            first_name="Concurrency",
            last_name="Student",
            nationality="LR",
            gender=self.gender,
        )

    def create_campus(self, *, code, name):
        """Create an active campus without housing commitments."""
        return Campus.objects.create(
            university=self.university,
            code=code,
            name=name,
            address="University Road",
            city="Taiyuan",
            province="Shanxi",
            country="CN",
            timezone="Asia/Shanghai",
        )

    def create_placement(
        self,
        *,
        actor=None,
        student=None,
        campus=None,
        **overrides,
    ):
        """Create a placement through the real domain service."""
        data = {
            "actor": actor if actor is not None else self.admin,
            "student": (
                student if student is not None else self.student
            ),
            "campus": campus if campus is not None else self.campus,
            "academic_year": self.year,
            "start_date": self.year.start_date,
            "campus_arrival_date": self.original_arrival,
            "reason": "Original academic placement",
        }

        data.update(overrides)

        return CampusAssignmentService.assign_student(**data)

    def transfer_placement(
        self,
        source,
        *,
        actor=None,
        destination=None,
        **overrides,
    ):
        """
        Transfer using the original source identity and version.

        These values represent the placement confirmation received
        by an administrator before the competing operation begins.
        """
        destination = (
            destination
            if destination is not None
            else self.destination
        )

        data = {
            "actor": actor if actor is not None else self.admin,
            "student": self.student,
            "new_campus": destination,
            "academic_year": self.year,
            "start_date": self.transfer_date,
            "expected_assignment_id": source.pk,
            "expected_updated_at": source.updated_at,
            "expected_destination_timezone": destination.timezone,
        }

        data.update(overrides)

        return CampusAssignmentService.transfer_student(**data)

    def end_placement(self, source, *, actor=None):
        """End the exact placement version originally reviewed."""
        return CampusAssignmentService.end_assignment(
            actor=actor if actor is not None else self.admin,
            assignment=source,
            end_date=self.transfer_date,
            expected_updated_at=source.updated_at,
        )

    def correct_arrival(self, source, timestamp, *, actor=None):
        """Submit an arrival correction using the reviewed version."""
        return CampusAssignmentService.record_arrival(
            actor=actor if actor is not None else self.admin,
            assignment=source,
            campus_arrival_date=timestamp,
            expected_updated_at=source.updated_at,
            expected_campus_timezone=self.campus.timezone,
        )

    def placements(self, *, student=None):
        """Return placement records for a student and academic year."""
        student = (
            student if student is not None else self.student
        )

        return (
            StudentAssignCampus.objects
            .for_student(student)
            .for_academic_year(self.year)
        )

    def placement_snapshot(self, placement):
        """Capture all persisted fields for rollback verification."""
        return (
            StudentAssignCampus.objects
            .filter(pk=placement.pk)
            .values()
            .get()
        )

    def assert_single_active_source(self, source):
        """Verify a rejected operation has not closed the source."""
        source.refresh_from_db()

        self.assertEqual(source.status, self.status.ACTIVE)
        self.assertIsNone(source.end_date)

        self.assertEqual(
            self.placements().active().get(),
            source,
        )

        self.assertEqual(self.placements().count(), 1)

    # =========================================================
    # TRANSACTION HELPERS
    # =========================================================

    @staticmethod
    def run_transaction(
        operation,
        *,
        barrier=None,
        short_timeout=False,
    ):
        """
        Execute an operation using a worker's database connection.

        Each thread receives its own connection. PostgreSQL timeouts
        prevent broken locking implementations from leaving tests
        waiting indefinitely.
        """
        database = connections["default"]

        try:
            with transaction.atomic(using="default"):
                with database.cursor() as cursor:
                    if short_timeout:
                        cursor.execute(
                            "SET LOCAL lock_timeout = '1000ms'"
                        )
                    else:
                        cursor.execute(
                            "SET LOCAL lock_timeout = '5000ms'"
                        )

                    cursor.execute(
                        "SET LOCAL statement_timeout = '10000ms'"
                    )

                if barrier is not None:
                    # Both transactions must reach this point before
                    # either starts its domain operation.
                    barrier.wait(timeout=10)

                result = operation()

            # Return only after the outer transaction commits.
            return result

        finally:
            database.close()

    @classmethod
    def run_race_worker(cls, name, operation, barrier):
        """
        Capture expected domain conflicts.

        Unexpected database errors and application exceptions are
        deliberately not suppressed.
        """
        try:
            result = cls.run_transaction(
                operation,
                barrier=barrier,
            )

        except ConflictError as exc:
            return {
                "operation": name,
                "outcome": "conflict",
                "message": str(exc.message),
            }

        return {
            "operation": name,
            "outcome": "committed",
            "pk": result.pk,
        }

    def run_race(
        self,
        first_name,
        first_operation,
        second_name,
        second_operation,
    ):
        """Run two competing operations in independent transactions."""
        barrier = Barrier(2)

        with ThreadPoolExecutor(max_workers=2) as executor:
            first = executor.submit(
                self.run_race_worker,
                first_name,
                first_operation,
                barrier,
            )

            second = executor.submit(
                self.run_race_worker,
                second_name,
                second_operation,
                barrier,
            )

            return [
                first.result(timeout=30),
                second.result(timeout=30),
            ]

    def assert_one_successful_operation(self, results):
        """Require exactly one committed operation and one conflict."""
        self.assertCountEqual(
            [result["outcome"] for result in results],
            ["committed", "conflict"],
        )

        return next(
            result
            for result in results
            if result["outcome"] == "committed"
        )

    def assert_lock_conflict(self, operation):
        """
        Verify that a worker cannot acquire a held database lock.

        PostgreSQL SQLSTATE 55P03 identifies a lock-acquisition
        timeout, rather than an unrelated operational failure.
        """
        with ThreadPoolExecutor(max_workers=1) as executor:
            future = executor.submit(
                self.run_transaction,
                operation,
                short_timeout=True,
            )

            with self.assertRaises(OperationalError) as error:
                future.result(timeout=15)

        cause = error.exception.__cause__

        sqlstate = (
            getattr(cause, "sqlstate", None)
            or getattr(cause, "pgcode", None)
        )

        self.assertEqual(
            sqlstate,
            "55P03",
            "Expected a PostgreSQL lock-acquisition timeout.",
        )

    # =========================================================
    # CONCURRENT PLACEMENT CREATION
    # =========================================================

    def test_concurrent_creation_allows_only_one_active_placement(self):
        results = self.run_race(
            "first-campus",
            lambda: self.create_placement(
                actor=self.admin,
                campus=self.campus,
            ),
            "second-campus",
            lambda: self.create_placement(
                actor=self.other_admin,
                campus=self.destination,
            ),
        )

        winner = self.assert_one_successful_operation(results)

        active = self.placements().active().get()

        self.assertEqual(active.pk, winner["pk"])
        self.assertEqual(self.placements().count(), 1)
        self.assertIsNone(active.end_date)

        expected_campus = (
            self.campus
            if winner["operation"] == "first-campus"
            else self.destination
        )

        self.assertEqual(active.campus_id, expected_campus.pk)

    def test_creation_requires_student_lock_without_existing_placement(
        self,
    ):
        """
        Verify serialization even when no placement exists to lock.
        """
        with transaction.atomic():
            Student.objects.select_for_update().get(
                pk=self.student.pk,
            )

            self.assert_lock_conflict(
                self.create_placement,
            )

            self.assertFalse(self.placements().exists())

        # The operation can succeed once the student lock is released.
        placement = self.create_placement()

        self.assertEqual(
            self.placements().active().get(),
            placement,
        )

    # =========================================================
    # COMPETING CAMPUS TRANSFERS
    # =========================================================

    def test_competing_transfers_create_only_one_destination(self):
        source = self.create_placement()

        results = self.run_race(
            "second-campus",
            lambda: self.transfer_placement(
                source,
                actor=self.admin,
                destination=self.destination,
            ),
            "third-campus",
            lambda: self.transfer_placement(
                source,
                actor=self.other_admin,
                destination=self.third_campus,
            ),
        )

        winner = self.assert_one_successful_operation(results)

        source.refresh_from_db()
        destination = self.placements().active().get()

        self.assertEqual(
            source.status,
            self.status.TRANSFERRED,
        )

        self.assertEqual(
            source.end_date,
            self.transfer_date,
        )

        self.assertEqual(
            source.campus_arrival_date,
            self.original_arrival,
        )

        self.assertEqual(
            source.reason,
            "Original academic placement",
        )

        self.assertEqual(destination.pk, winner["pk"])
        self.assertEqual(destination.start_date, source.end_date)

        self.assertIsNone(destination.end_date)
        self.assertIsNone(destination.campus_arrival_date)

        self.assertEqual(self.placements().count(), 2)

        expected_campus = (
            self.destination
            if winner["operation"] == "second-campus"
            else self.third_campus
        )

        self.assertEqual(
            destination.campus_id,
            expected_campus.pk,
        )

    def test_transfer_and_ending_cannot_both_succeed(self):
        source = self.create_placement()

        results = self.run_race(
            "transfer",
            lambda: self.transfer_placement(
                source,
                actor=self.admin,
            ),
            "end",
            lambda: self.end_placement(
                source,
                actor=self.other_admin,
            ),
        )

        winner = self.assert_one_successful_operation(results)

        source.refresh_from_db()

        self.assertEqual(source.end_date, self.transfer_date)

        self.assertEqual(
            source.campus_arrival_date,
            self.original_arrival,
        )

        if winner["operation"] == "transfer":
            self.assertEqual(
                source.status,
                self.status.TRANSFERRED,
            )

            destination = self.placements().active().get()

            self.assertEqual(destination.pk, winner["pk"])

            self.assertEqual(
                destination.campus_id,
                self.destination.pk,
            )

            self.assertEqual(self.placements().count(), 2)

        else:
            self.assertEqual(
                source.status,
                self.status.ENDED,
            )

            self.assertFalse(
                self.placements().active().exists(),
            )

            self.assertEqual(self.placements().count(), 1)

    # =========================================================
    # CONCURRENT ARRIVAL CORRECTIONS
    # =========================================================

    def test_competing_arrival_corrections_reject_stale_version(self):
        source = self.create_placement()

        first_arrival = (
            self.original_arrival + timedelta(minutes=10)
        )

        second_arrival = (
            self.original_arrival + timedelta(minutes=20)
        )

        results = self.run_race(
            "first-arrival",
            lambda: self.correct_arrival(
                source,
                first_arrival,
                actor=self.admin,
            ),
            "second-arrival",
            lambda: self.correct_arrival(
                source,
                second_arrival,
                actor=self.other_admin,
            ),
        )

        winner = self.assert_one_successful_operation(results)

        source.refresh_from_db()

        expected_arrival = (
            first_arrival
            if winner["operation"] == "first-arrival"
            else second_arrival
        )

        self.assertEqual(
            source.campus_arrival_date,
            expected_arrival,
        )

        self.assert_single_active_source(source)

    def test_arrival_correction_and_transfer_reject_stale_operation(self):
        source = self.create_placement()

        corrected_arrival = (
            self.original_arrival + timedelta(minutes=15)
        )

        results = self.run_race(
            "arrival",
            lambda: self.correct_arrival(
                source,
                corrected_arrival,
                actor=self.admin,
            ),
            "transfer",
            lambda: self.transfer_placement(
                source,
                actor=self.other_admin,
            ),
        )

        winner = self.assert_one_successful_operation(results)

        source.refresh_from_db()

        if winner["operation"] == "arrival":
            self.assertEqual(
                source.campus_arrival_date,
                corrected_arrival,
            )

            self.assert_single_active_source(source)

        else:
            self.assertEqual(
                source.status,
                self.status.TRANSFERRED,
            )

            self.assertEqual(
                source.campus_arrival_date,
                self.original_arrival,
            )

            destination = self.placements().active().get()

            self.assertEqual(destination.pk, winner["pk"])

            self.assertIsNone(
                destination.campus_arrival_date,
            )

            self.assertEqual(self.placements().count(), 2)

    def test_arrival_correction_and_ending_reject_stale_operation(self):
        source = self.create_placement()

        corrected_arrival = (
            self.original_arrival + timedelta(minutes=15)
        )

        results = self.run_race(
            "arrival",
            lambda: self.correct_arrival(
                source,
                corrected_arrival,
                actor=self.admin,
            ),
            "end",
            lambda: self.end_placement(
                source,
                actor=self.other_admin,
            ),
        )

        winner = self.assert_one_successful_operation(results)

        source.refresh_from_db()

        if winner["operation"] == "arrival":
            self.assertEqual(
                source.campus_arrival_date,
                corrected_arrival,
            )

            self.assert_single_active_source(source)

        else:
            self.assertEqual(
                source.status,
                self.status.ENDED,
            )

            self.assertEqual(
                source.end_date,
                self.transfer_date,
            )

            self.assertEqual(
                source.campus_arrival_date,
                self.original_arrival,
            )

            self.assertFalse(
                self.placements().active().exists(),
            )

        self.assertEqual(self.placements().count(), 1)

    # =========================================================
    # CAMPUS DEACTIVATION AND PLACEMENT CREATION
    # =========================================================

    def test_campus_deactivation_blocks_concurrent_creation(self):
        def create_placement():
            return self.create_placement(
                actor=self.other_admin,
                campus=self.campus,
            )

        with transaction.atomic():
            CampusService.deactivate_campus(
                actor=self.admin,
                campus=self.campus,
            )

            self.assert_lock_conflict(create_placement)

        # Retry with the original campus instance. The service must
        # reload it instead of trusting its previously active state.
        with self.assertRaises(ValidationError) as error:
            create_placement()

        self.assertIn("campus", error.exception.message)

        self.campus.refresh_from_db()

        self.assertFalse(self.campus.is_active)
        self.assertFalse(self.placements().exists())

    def test_creation_protects_campus_reference_until_commit(self):
        def deactivate_campus():
            return CampusService.deactivate_campus(
                actor=self.other_admin,
                campus=self.campus,
            )

        with transaction.atomic():
            placement = self.create_placement()

            self.assert_lock_conflict(deactivate_campus)

        # Academic placement references do not prohibit campus
        # deactivation after the placement transaction has committed.
        deactivate_campus()

        placement.refresh_from_db()
        self.campus.refresh_from_db()

        self.assertFalse(self.campus.is_active)

        self.assertEqual(
            placement.status,
            self.status.ACTIVE,
        )

        self.assertEqual(placement.campus_id, self.campus.pk)

    # =========================================================
    # CAMPUS DEACTIVATION AND TRANSFER
    # =========================================================

    def test_destination_deactivation_blocks_concurrent_transfer(self):
        source = self.create_placement()

        original = self.placement_snapshot(source)

        def transfer():
            return self.transfer_placement(
                source,
                actor=self.other_admin,
            )

        with transaction.atomic():
            CampusService.deactivate_campus(
                actor=self.admin,
                campus=self.destination,
            )

            self.assert_lock_conflict(transfer)

        with self.assertRaises(ValidationError) as error:
            transfer()

        self.assertIn(
            "new_campus",
            error.exception.message,
        )

        self.assertEqual(
            self.placement_snapshot(source),
            original,
        )

        self.assert_single_active_source(source)

    def test_transfer_protects_destination_campus_until_commit(self):
        source = self.create_placement()

        def deactivate_destination():
            return CampusService.deactivate_campus(
                actor=self.other_admin,
                campus=self.destination,
            )

        with transaction.atomic():
            destination = self.transfer_placement(source)

            self.assert_lock_conflict(
                deactivate_destination,
            )

        deactivate_destination()

        source.refresh_from_db()
        destination.refresh_from_db()
        self.destination.refresh_from_db()

        self.assertFalse(self.destination.is_active)

        self.assertEqual(
            source.status,
            self.status.TRANSFERRED,
        )

        self.assertEqual(
            destination.status,
            self.status.ACTIVE,
        )

        self.assertEqual(
            self.placements().active().get(),
            destination,
        )

        self.assertEqual(self.placements().count(), 2)

    # =========================================================
    # ACADEMIC YEAR DEACTIVATION AND TRANSFER
    # =========================================================

    def test_year_deactivation_blocks_concurrent_transfer(self):
        source = self.create_placement()

        original = self.placement_snapshot(source)

        def transfer():
            return self.transfer_placement(
                source,
                actor=self.other_admin,
            )

        with transaction.atomic():
            AcademicYearService.deactivate(
                actor=self.admin,
                academic_year=self.year,
            )

            self.assert_lock_conflict(transfer)

        with self.assertRaises(ValidationError) as error:
            transfer()

        self.assertIn(
            "academic_year",
            error.exception.message,
        )

        self.assertEqual(
            self.placement_snapshot(source),
            original,
        )

        self.assert_single_active_source(source)

    def test_transfer_protects_academic_year_until_commit(self):
        source = self.create_placement()

        def deactivate_year():
            return AcademicYearService.deactivate(
                actor=self.other_admin,
                academic_year=self.year,
            )

        with transaction.atomic():
            destination = self.transfer_placement(source)

            self.assert_lock_conflict(deactivate_year)

        deactivate_year()

        self.year.refresh_from_db()
        destination.refresh_from_db()
        source.refresh_from_db()

        self.assertFalse(self.year.is_active)

        self.assertEqual(
            source.status,
            self.status.TRANSFERRED,
        )

        self.assertEqual(
            destination.status,
            self.status.ACTIVE,
        )

        self.assertEqual(
            self.placements().active().get(),
            destination,
        )

    # =========================================================
    # ARRIVAL TIMEZONE CONFIGURATION
    # =========================================================

    def test_arrival_correction_protects_campus_timezone_until_commit(
        self,
    ):
        source = self.create_placement()

        corrected_arrival = (
            self.original_arrival + timedelta(minutes=30)
        )

        def change_timezone():
            # Simulate a configuration-level database update.
            # Ordinary CampusService updates do not currently
            # expose timezone changes.
            return Campus.objects.filter(
                pk=self.campus.pk,
            ).update(timezone="Asia/Tokyo")

        with transaction.atomic():
            self.correct_arrival(
                source,
                corrected_arrival,
            )

            self.assert_lock_conflict(change_timezone)

        change_timezone()

        source.refresh_from_db()
        self.campus.refresh_from_db()

        self.assertEqual(
            self.campus.timezone,
            "Asia/Tokyo",
        )

        # A later configuration change must not rewrite the
        # previously recorded absolute arrival timestamp.
        self.assertEqual(
            source.campus_arrival_date,
            corrected_arrival,
        )

        self.assert_single_active_source(source)

    # =========================================================
    # CONCURRENCY BETWEEN DIFFERENT STUDENTS
    # =========================================================

    def test_different_students_can_share_campus_and_year_locks(self):
        """
        Shared reference locks must permit unrelated students to
        receive placements without unnecessary serialization.
        """
        def create_for_other_student():
            return self.create_placement(
                actor=self.other_admin,
                student=self.other_student,
                campus=self.campus,
            )

        with transaction.atomic():
            first = self.create_placement(
                student=self.student,
                campus=self.campus,
            )

            # Keep the first transaction open while the other
            # student receives a placement at the same campus.
            with ThreadPoolExecutor(max_workers=1) as executor:
                future = executor.submit(
                    self.run_transaction,
                    create_for_other_student,
                    short_timeout=True,
                )

                second = future.result(timeout=15)

        self.assertEqual(
            first.student_id,
            self.student.pk,
        )

        self.assertEqual(
            second.student_id,
            self.other_student.pk,
        )

        self.assertEqual(first.campus_id, second.campus_id)

        self.assertEqual(
            first.academic_year_id,
            second.academic_year_id,
        )

        self.assertEqual(
            self.placements(student=self.student)
            .active()
            .count(),
            1,
        )

        self.assertEqual(
            self.placements(student=self.other_student)
            .active()
            .count(),
            1,
        )