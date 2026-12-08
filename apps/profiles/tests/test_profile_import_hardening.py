"""
Regression tests for the bulk import security and integrity contract.

Verify duplicate identity handling, safe credential reconciliation,
campus-local arrival validation and transactional reference checks.
"""

from datetime import date, datetime
from datetime import timezone as datetime_timezone

from django.test import SimpleTestCase, TestCase, override_settings
from django.utils import timezone

from apps.accounts.models import User
from apps.accommodations.models import Campus
from apps.core.exceptions import ConflictError, ValidationError
from apps.core.models.gender_model import Gender

from apps.profiles.bulk_import.forms import StudentImportRowForm
from apps.profiles.bulk_import.service import (
    ProfilesImportService,
    _reconcile_claim_account,
    _RowOutcome,
)
from apps.profiles.bulk_import.tabular import ImportRow

from apps.profiles.student.models.academic_year import AcademicYear
from apps.profiles.student.models.campus_assignment import (
    StudentAssignCampus,
)
from apps.profiles.student.models.program import Program
from apps.profiles.student.models.student_models import Student

from apps.university.models import University


class ImportSensitiveRepresentationTests(SimpleTestCase):
    """Verify sensitive values are excluded from object representations."""

    def test_internal_outcome_does_not_expose_password(self):
        password = "SensitiveTemporaryPassword123"

        outcome = _RowOutcome(
            status="created",
            temporary_password=password,
        )

        self.assertNotIn(password, repr(outcome))
        self.assertNotIn(password, str(outcome))

        self.assertEqual(
            outcome.temporary_password,
            password,
        )

    def test_import_row_representation_excludes_personal_data(self):
        row = ImportRow(
            number=2,
            values={
                "first_name": "SensitiveStudentName",
                "date_of_birth": "2003-04-08",
            },
        )

        self.assertNotIn(
            "SensitiveStudentName",
            repr(row),
        )

        self.assertNotIn(
            "2003-04-08",
            repr(row),
        )


@override_settings(USE_TZ=True, TIME_ZONE="UTC")
class ProfileImportHardeningTests(TestCase):
    """Exercise hardened imports using real institutional records."""

    @classmethod
    def setUpTestData(cls):
        cls.admin = User.objects.create_superuser(
            email="import-hardening@example.com",
            password="ImportHardeningPassword123!",
        )

        cls.gender, _ = Gender.objects.get_or_create(
            code="M",
            defaults={"name": "Male"},
        )

        university = University.objects.create(
            code="UNI",
            name="Test University",
        )

        cls.campus = Campus.objects.create(
            university=university,
            code="MAIN",
            name="Main Campus",
            address="University Road",
            city="Taiyuan",
            province="Shanxi",
            country="CN",
            timezone="Asia/Shanghai",
        )

        cls.year = AcademicYear.objects.create(
            name="2025/2026",
            start_date=date(2025, 9, 1),
            end_date=date(2026, 8, 31),
            is_active=True,
            is_current=False,
        )

        cls.program = Program.objects.create(
            code="LANG-ZH",
            name="Chinese Language",
            program_type=Program.ProgramType.LANGUAGE,
            instruction_language=Program.InstructionLanguage.CHINESE,
        )

    def student_data(self, **overrides):
        """Construct an ordinary valid student import record."""
        data = {
            "student_id": "0000000001",
            "first_name": "Amara",
            "middle_name": "",
            "last_name": "Mensah",
            "date_of_birth": "2003-04-08",
            "gender_id": self.gender.pk,
            "nationality": "LR",
        }

        data.update(overrides)

        return data

    def campus_data(self, **overrides):
        """Construct a record containing academic campus placement."""
        data = self.student_data(
            academic_year=self.year.name,
            campus_id=self.campus.pk,
            campus_start_date="2025-09-01",
            campus_arrival_date="2025-09-02T09:15:29",
        )

        data.update(overrides)

        return data

    def import_rows(self, rows, *, dry_run=False):
        return ProfilesImportService.run(
            actor=self.admin,
            kind="students",
            rows=rows,
            dry_run=dry_run,
        )

    # =========================================================
    # DUPLICATE IDENTIFIERS
    # =========================================================

    def test_all_duplicate_occurrences_are_rejected(self):
        rows = [
            ImportRow(
                2,
                self.student_data(
                    student_id="0000000001",
                ),
            ),
            ImportRow(
                3,
                self.student_data(
                    student_id="0000000002",
                ),
            ),
            ImportRow(
                4,
                self.student_data(
                    student_id="0000000001",
                    first_name="Conflicting",
                ),
            ),
        ]

        results = self.import_rows(rows)

        self.assertEqual(
            [result.status for result in results],
            ["failed", "created", "failed"],
        )

        self.assertFalse(
            Student.objects.filter(
                student_id="0000000001",
            ).exists(),
        )

        self.assertTrue(
            Student.objects.filter(
                student_id="0000000002",
            ).exists(),
        )

        self.assertIn(
            "multiple times",
            results[0].message,
        )

        self.assertIn(
            "multiple times",
            results[2].message,
        )

    def test_duplicate_detection_normalizes_whitespace(self):
        rows = [
            ImportRow(
                2,
                self.student_data(
                    student_id="0000000001",
                ),
            ),
            ImportRow(
                3,
                self.student_data(
                    student_id=" 0000000001 ",
                ),
            ),
        ]

        results = self.import_rows(rows)

        self.assertEqual(
            [result.status for result in results],
            ["failed", "failed"],
        )

    def test_identifiable_invalid_row_still_blocks_duplicate(self):
        rows = [
            ImportRow(
                2,
                self.student_data(),
            ),
            ImportRow(
                3,
                self.student_data(),
                error="Malformed spreadsheet row.",
            ),
        ]

        results = self.import_rows(rows)

        self.assertEqual(
            [result.status for result in results],
            ["failed", "failed"],
        )

        self.assertFalse(
            Student.objects.filter(
                student_id="0000000001",
            ).exists(),
        )

    def test_numeric_identifier_is_not_silently_converted(self):
        results = self.import_rows([
            ImportRow(
                2,
                self.student_data(student_id=12345),
            ),
        ])

        self.assertEqual(
            results[0].status,
            "failed",
        )

        self.assertIn(
            "supplied as text",
            results[0].message,
        )

        self.assertFalse(
            Student.objects.filter(
                student_id="12345",
            ).exists(),
        )

    def test_duplicate_detection_applies_to_dry_run(self):
        rows = [
            ImportRow(2, self.student_data()),
            ImportRow(3, self.student_data()),
        ]

        results = self.import_rows(
            rows,
            dry_run=True,
        )

        self.assertEqual(
            [result.status for result in results],
            ["failed", "failed"],
        )

        self.assertTrue(
            all(
                not result.temporary_password
                for result in results
            ),
        )

    # =========================================================
    # CAMPUS ARRIVAL INTERPRETATION
    # =========================================================

    def test_local_arrival_uses_selected_campus_timezone(self):
        form = StudentImportRowForm(
            self.campus_data(),
        )

        self.assertTrue(
            form.is_valid(),
            form.errors,
        )

        self.assertEqual(
            form.cleaned_data["campus_arrival_date"],
            datetime(
                2025, 9, 2, 1, 15, 29,
                tzinfo=datetime_timezone.utc,
            ),
        )

        self.assertEqual(
            form.cleaned_data["expected_campus_timezone"],
            "Asia/Shanghai",
        )

    def test_explicit_timezone_offset_preserves_absolute_timestamp(
        self,
    ):
        form = StudentImportRowForm(
            self.campus_data(
                campus_arrival_date="2025-09-02T09:15:29+09:00",
            ),
        )

        self.assertTrue(
            form.is_valid(),
            form.errors,
        )

        self.assertEqual(
            form.cleaned_data["campus_arrival_date"],
            datetime(
                2025, 9, 2, 0, 15, 29,
                tzinfo=datetime_timezone.utc,
            ),
        )

        self.assertIsNone(
            form.cleaned_data["expected_campus_timezone"],
        )

    def test_date_only_arrival_is_rejected(self):
        form = StudentImportRowForm(
            self.campus_data(
                campus_arrival_date="2025-09-02",
            ),
        )

        self.assertFalse(form.is_valid())

        self.assertIn(
            "campus_arrival_date",
            form.errors,
        )

    def test_excel_datetime_arrival_is_rejected(self):
        form = StudentImportRowForm(
            self.campus_data(
                campus_arrival_date=datetime(
                    2025, 9, 2, 0, 0,
                ),
            ),
        )

        self.assertFalse(form.is_valid())

        self.assertIn(
            "campus_arrival_date",
            form.errors,
        )

    def test_import_persists_correct_absolute_arrival(self):
        results = self.import_rows([
            ImportRow(
                2,
                self.campus_data(),
            ),
        ])

        self.assertEqual(
            results[0].status,
            "created",
            results[0].message,
        )

        placement = StudentAssignCampus.objects.get(
            student__student_id="0000000001",
        )

        self.assertEqual(
            placement.campus_arrival_date,
            datetime(
                2025, 9, 2, 1, 15, 29,
                tzinfo=datetime_timezone.utc,
            ),
        )

    # =========================================================
    # TRANSACTIONAL REFERENCE VALIDATION
    # =========================================================

    def test_timezone_change_rolls_back_student_provisioning(self):
        form = StudentImportRowForm(
            self.campus_data(),
        )

        self.assertTrue(
            form.is_valid(),
            form.errors,
        )

        cleaned_data = form.cleaned_data.copy()

        Campus.objects.filter(
            pk=self.campus.pk,
        ).update(
            timezone="Asia/Tokyo",
        )

        original_account_count = User.objects.count()

        with self.assertRaises(ConflictError):
            ProfilesImportService._create_student_row(
                self.admin,
                cleaned_data,
            )

        self.assertEqual(
            User.objects.count(),
            original_account_count,
        )

        self.assertFalse(
            Student.objects.filter(
                student_id="0000000001",
            ).exists(),
        )

    def test_inactive_year_rolls_back_student_enrollment_import(self):
        form = StudentImportRowForm(
            self.student_data(
                academic_year=self.year.name,
                program_code=self.program.code,
                enrollment_start_date="2025-09-01",
            ),
        )

        self.assertTrue(
            form.is_valid(),
            form.errors,
        )

        cleaned_data = form.cleaned_data.copy()

        AcademicYear.objects.filter(
            pk=self.year.pk,
        ).update(is_active=False)

        original_account_count = User.objects.count()

        with self.assertRaises(ValidationError) as error:
            ProfilesImportService._create_student_row(
                self.admin,
                cleaned_data,
            )

        self.assertIn(
            "academic_year",
            error.exception.message,
        )

        self.assertEqual(
            User.objects.count(),
            original_account_count,
        )

        self.assertFalse(
            Student.objects.filter(
                student_id="0000000001",
            ).exists(),
        )

    # =========================================================
    # LEGACY CREDENTIAL RECONCILIATION
    # =========================================================

    def create_legacy_account(self, **overrides):
        user = User.objects.create_student(
            date_of_birth=date(2003, 4, 8),
        )

        user.set_unusable_password()

        user.save(update_fields=["password"])

        if overrides:
            User.objects.filter(
                pk=user.pk,
            ).update(**overrides)

            user.refresh_from_db()

        return user

    def reconcile_account(self, user):
        return _reconcile_claim_account(
            user,
            {
                "date_of_birth": user.date_of_birth,
                "account_email": "",
            },
        )

    def test_never_used_legacy_account_can_receive_credential(self):
        user = self.create_legacy_account()

        account, password = self.reconcile_account(
            user,
        )

        self.assertTrue(password)

        account.refresh_from_db()

        self.assertTrue(
            account.check_password(password),
        )

        self.assertFalse(account.is_claimed)

    def test_account_with_previous_login_cannot_be_repaired(self):
        user = self.create_legacy_account(
            last_login=timezone.now(),
        )

        original_password = user.password

        with self.assertRaises(ValidationError):
            self.reconcile_account(user)

        user.refresh_from_db()

        self.assertEqual(
            user.password,
            original_password,
        )

    def test_claimed_account_password_is_not_replaced(self):
        user = self.create_legacy_account(
            is_claimed=True,
        )

        original_password = user.password

        account, password = self.reconcile_account(
            user,
        )

        self.assertEqual(password, "")

        account.refresh_from_db()

        self.assertEqual(
            account.password,
            original_password,
        )

    def test_privileged_account_cannot_be_repaired(self):
        user = self.create_legacy_account(
            is_staff=True,
        )

        original_password = user.password

        with self.assertRaises(ValidationError):
            self.reconcile_account(user)

        user.refresh_from_db()

        self.assertEqual(
            user.password,
            original_password,
        )

    def test_locked_account_cannot_be_repaired(self):
        user = self.create_legacy_account(
            accountStatus=User.AccountStatus.LOCKED,
        )

        original_password = user.password

        with self.assertRaises(ValidationError):
            self.reconcile_account(user)

        user.refresh_from_db()

        self.assertEqual(
            user.password,
            original_password,
        )