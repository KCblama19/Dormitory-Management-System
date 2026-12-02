"""Regression checks for catalog access, provisioning and bulk import."""

from datetime import date
from types import SimpleNamespace
from unittest.mock import patch

from django.contrib.admin import AdminSite
from django.test import (
    RequestFactory, 
    TestCase,
    SimpleTestCase,
)

from apps.core.models.gender_model import Gender
from apps.accounts.models import User
from apps.core.exceptions import PermissionDenied, ValidationError
from apps.profiles.academic_catalog.admin import register_academic_catalog
from apps.profiles.bulk_import.service import ROW_FORMS, ProfilesImportService
from apps.profiles.bulk_import.tabular import ImportRow
from apps.profiles.student.models.degree import Degree
from apps.profiles.student.models.department import Department
from apps.profiles.student.models.major import Major
from apps.profiles.student.models.program import Program
from apps.profiles.bulk_import.service import ImportResult


def actor(role):
    return User(account_type=role, accountStatus=User.AccountStatus.ACTIVE, is_active=True)


class AcademicCatalogTests(TestCase):
    def test_catalog_registers_each_model(self):
        site = AdminSite(name="academic_catalog_tests")
        register_academic_catalog(site)
        for model in (Degree, Department, Major, Program):
            self.assertTrue(site.is_registered(model))

    def test_catalog_admin_is_read_only(self):

        site = AdminSite(name="academic_catalog_tests")
        register_academic_catalog(site)

        request = RequestFactory().post("/")

        for model in (Degree, Department, Major, Program):

            model_admin = site.get_model_admin(model)

            for role in (
                User.AccountType.ADMIN,
                User.AccountType.STAFF,
                User.AccountType.STUDENT,
            ):
                with self.subTest(
                    model=model.__name__,
                    role=role,
                ):
                    request.user = actor(role)

                    self.assertEqual(
                        model_admin.has_view_permission(request),
                        role == User.AccountType.ADMIN,
                    )

                    self.assertFalse(
                        model_admin.has_add_permission(request)
                    )

                    self.assertFalse(
                        model_admin.has_change_permission(request)
                    )

                    self.assertFalse(
                        model_admin.has_delete_permission(request)
                    )

            request.user = actor(User.AccountType.ADMIN)
            request.user.accountStatus = User.AccountStatus.LOCKED

            self.assertFalse(
                model_admin.has_view_permission(request)
            )

    def test_inactive_department_hides_program_for_new_enrollment(self):
        department = Department.objects.create(code="SOC", name="Social Sciences")
        major = Major.objects.create(code="SOC", name="Sociology", department=department)
        degree = Degree.objects.create(
            code="BA", name="Bachelor of Arts", academic_level=Degree.AcademicLevel.UNDERGRADUATE,
        )
        program = Program.objects.create(
            code="BA-SOC-EN", name="BA Sociology", program_type=Program.ProgramType.DEGREE,
            instruction_language=Program.InstructionLanguage.ENGLISH,
            degree=degree, major=major,
        )
        self.assertTrue(Program.objects.available_for_enrollment().filter(pk=program.pk).exists())
        department.is_active = False
        department.save(update_fields=["is_active"])
        self.assertFalse(Program.objects.available_for_enrollment().filter(pk=program.pk).exists())


class UserProvisioningTests(TestCase):
    def test_student_account_has_no_institutional_id_field(self):
        user = User.objects.create_student(
            date_of_birth=date(2003, 4, 8), password="unique-temporary-password",
        )
        self.assertNotIn("student_id", [field.name for field in User._meta.fields])
        self.assertEqual(user.account_type, User.AccountType.STUDENT)
        self.assertEqual(user.accountStatus, User.AccountStatus.ACTIVE)
        self.assertFalse(user.is_claimed)
        self.assertFalse(user.is_staff)
        self.assertTrue(user.check_password("unique-temporary-password"))

    def test_staff_account_has_no_institutional_id_field(self):
        user = User.objects.create_staff(
            date_of_birth=date(1990, 1, 1), password="unique-temporary-password",
        )
        self.assertNotIn("staff_id", [field.name for field in User._meta.fields])
        self.assertEqual(user.account_type, User.AccountType.STAFF)
        self.assertFalse(user.is_staff)  # Django admin access and building-staff role differ.

    def test_superuser_requires_email(self):
        with self.assertRaises(ValueError):
            User.objects.create_superuser(password="another-long-password")
        user = User.objects.create_superuser(
            email="admin@example.com", password="another-long-password",
            date_of_birth=date(1980, 1, 1),
        )
        self.assertTrue(user.is_superuser)
        self.assertTrue(user.is_claimed)
        self.assertEqual(user.primary_identifier, "admin@example.com")

    def test_account_creation_rejects_wrong_role(self):
        with self.assertRaises(ValueError):
            User.objects.create_student(
                date_of_birth=date(2003, 4, 8), account_type=User.AccountType.STAFF,
            )


class BulkImportTests(TestCase):
   
    def setUp(self):
        self.admin = actor(User.AccountType.ADMIN)

        self.gender, _ = Gender.objects.get_or_create(
            code="M",
            defaults={"name": "Male"},
        )
    
    @staticmethod
    def fake_form(values):
        return SimpleNamespace(is_valid=lambda: True, cleaned_data=values)

    def test_failed_row_rolls_back_but_next_row_succeeds(self):
        from apps.profiles.bulk_import.service import _RowOutcome

        def fake_creator(actor, data):
            Department.objects.create(code=data["code"], name="Transaction marker")
            if data.get("fails"):
                raise ValidationError("Deliberate validation failure")
            return _RowOutcome("created")

        rows = [
            ImportRow(2, {"student_id": "BAD", "code": "FAIL", "fails": True}),
            ImportRow(3, {"student_id": "OK", "code": "PASS"}),
        ]
        with (
            patch.dict(ROW_FORMS, {"students": self.fake_form}),
            patch.object(ProfilesImportService, "_create_student_row", side_effect=fake_creator),
        ):
            results = ProfilesImportService.run(actor=self.admin, kind="students", rows=rows)
        self.assertEqual([row.status for row in results], ["failed", "created"])
        self.assertFalse(Department.objects.filter(code="FAIL").exists())
        self.assertTrue(Department.objects.filter(code="PASS").exists())

    def test_dry_run_rolls_back_and_hides_temporary_password(self):
        from apps.profiles.bulk_import.service import _RowOutcome

        def fake_creator(actor, data):
            Department.objects.create(code="DRY", name="Temporary")
            return _RowOutcome("created", "secret")

        with (
            patch.dict(ROW_FORMS, {"staff": self.fake_form}),
            patch.object(ProfilesImportService, "_create_staff_row", side_effect=fake_creator),
        ):
            results = ProfilesImportService.run(
                actor=self.admin, kind="staff",
                rows=[ImportRow(2, {"staff_id": "S1"})], dry_run=True,
            )
        self.assertEqual(results[0].status, "would_create")
        self.assertEqual(results[0].temporary_password, "")
        self.assertFalse(Department.objects.filter(code="DRY").exists())

    def test_non_admin_cannot_import(self):
        with self.assertRaises(PermissionDenied):
            ProfilesImportService.run(actor=actor(User.AccountType.STAFF), kind="staff", rows=[])

    def test_student_row_creates_identity_without_id_on_user(self):
        data = dict(
            student_id="0000000003", date_of_birth=date(2003, 4, 8), account_email="",
            first_name="Amara", middle_name="", last_name="Example", gender_id=self.gender,
            nationality="LR", bio="", admission_status="", eligibility_status="",
            program_code=None, academic_year=None, enrollment_start_date=None,
            year_of_study=None, expected_graduation_date=None,
            campus_id=None, campus_start_date=None, campus_arrival_date=None,
        )
        with patch(
            "apps.profiles.bulk_import.service.StudentService.create_student",
            return_value=SimpleNamespace(pk=2),
        ) as profile_create:
            outcome = ProfilesImportService._create_student_row(self.admin, data)
        self.assertEqual(outcome.status, "created")
        self.assertTrue(outcome.temporary_password)
        user = User.objects.get(pk=profile_create.call_args.kwargs["user"].pk)
        self.assertEqual(user.account_type, User.AccountType.STUDENT)
        self.assertTrue(user.check_password(outcome.temporary_password))
        self.assertEqual(profile_create.call_args.kwargs["student_id"], "0000000003")

    def test_profile_failure_rolls_back_new_user(self):
        data = dict(
            student_id="0000000004", date_of_birth=date(2003, 4, 8), account_email="",
            first_name="Amara", middle_name="", last_name="Example", gender_id=self.gender,
            nationality="LR", bio="", admission_status="", eligibility_status="",
            program_code=None, academic_year=None, enrollment_start_date=None,
            year_of_study=None, expected_graduation_date=None,
            campus_id=None, campus_start_date=None, campus_arrival_date=None,
        )
        before = User.objects.count()
        with (
            patch.dict(ROW_FORMS, {"students": self.fake_form}),
            patch("apps.profiles.bulk_import.service.StudentService.create_student", side_effect=ValidationError("Bad profile")),
        ):
            results = ProfilesImportService.run(
                actor=self.admin, kind="students", rows=[ImportRow(2, data)],
            )
        self.assertEqual(results[0].status, "failed")
        self.assertEqual(User.objects.count(), before)

class ImportCredentialDisclosureTests(SimpleTestCase):
    """Protect sensitive credentials from ordinary result inspection."""

    def test_import_result_representation_excludes_password(self):

        password = "SensitiveTemporaryPassword123!"

        result = ImportResult(
            row=1,
            status="created",
            identifier="STU001",
            temporary_password=password,
        )

        self.assertNotIn(password, repr(result))
        self.assertNotIn(password, str(result))

        # Authorized credential export must remain possible.
        self.assertEqual(
            result.temporary_password,
            password,
        )
        