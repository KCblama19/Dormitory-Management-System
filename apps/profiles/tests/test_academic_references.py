from datetime import date, timedelta
from unittest.mock import patch

from django.contrib.admin.models import LogEntry
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db.models import ProtectedError
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import User
from apps.core.exceptions import ConflictError, PermissionDenied, ValidationError
from apps.core.models.gender_model import Gender
from apps.profiles.academic_catalog.imports import execute_catalog_import, preview_catalog_import
from apps.profiles.bulk_import.batch_service import configuration_digest
from apps.profiles.bulk_import.execution import process_next_row
from apps.profiles.bulk_import.models import ImportBatch
from apps.profiles.bulk_import.tabular import ImportRow
from apps.profiles.models import AcademicYear, Department, Program, Staff, Student, StudentAcademicReference
from apps.profiles.student.services.academic_reference_service import update_academic_reference
from apps.profiles.student.services.enrollment_service import EnrollmentService
from apps.profiles.tests.test_profile_import_workflow import KEY, confirm, setup_catalog, stage


@override_settings(PROFILE_IMPORT_CREDENTIAL_KEY=KEY)
class AcademicReferenceTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.admin = User.objects.create_superuser(email="a53-admin@example.test", password="Fictional-A53")
        cls.gender, _ = Gender.objects.get_or_create(code="M", defaults={"name": "Male"})
        for attr, identifier in (("student", "0000000101"), ("other", "0000000102")):
            user = User.objects.create_student(date_of_birth=date(2003, 4, 8))
            user.is_claimed = True
            user.save(update_fields=["is_claimed"])
            setattr(cls, attr, Student.objects.create(
                user=user, student_id=identifier, first_name="Fictional",
                last_name="Student", gender=cls.gender, nationality="GH",
            ))
        cls.today = timezone.localdate()
        cls.cohort = AcademicYear.objects.create(
            name="Fictional intake", start_date=cls.today - timedelta(days=730),
            end_date=cls.today - timedelta(days=365),
        )
        cls.enrollment_year = AcademicYear.objects.create(
            name="Fictional program", start_date=cls.today - timedelta(days=30),
            end_date=cls.today + timedelta(days=300),
        )
        cls.program = Program.objects.create(
            code="EX-EN", name="Fictional Exchange", program_type=Program.ProgramType.EXCHANGE,
            instruction_language=Program.InstructionLanguage.ENGLISH,
        )
        cls.language = Program.objects.create(
            code="LANG-ZH", name="Fictional Language", program_type=Program.ProgramType.LANGUAGE,
            instruction_language=Program.InstructionLanguage.CHINESE,
        )

    def update_reference(self, **values):
        return update_academic_reference(actor=self.admin, student=self.student, values=values)

    def enroll(self):
        return EnrollmentService.create_enrollment(
            actor=self.admin, student=self.student, program=self.language,
            academic_year=self.enrollment_year, start_date=self.today - timedelta(days=2),
        )

    def test_summary_scope_and_reference_protection(self):
        detail = reverse("profiles:student-detail", args=[self.student.pk])
        edit = reverse("profiles:student-academic-reference", args=[self.student.pk])
        self.client.force_login(self.admin)
        self.assertContains(self.client.get(detail), "No academic information recorded")
        response = self.client.post(edit, {
            "program": self.program.pk, "admission_cohort": self.cohort.pk, "year_of_study": 6,
        })
        self.assertRedirects(response, detail + "#academic-information")
        self.assertIsNone(self.student.current_enrollment)
        reference = StudentAcademicReference.objects.get(student=self.student)
        self.assertEqual(reference.updated_by, self.admin)
        self.assertEqual(reference.year_of_study, 6)
        with self.assertRaises(ProtectedError):
            self.student.delete()
        with self.assertRaises(ProtectedError):
            self.cohort.delete()
        with self.assertRaises(ProtectedError):
            self.program.delete()
        self.client.force_login(self.student.user)
        self.assertContains(self.client.get(detail), self.program.name)
        self.assertEqual(self.client.post(edit, {}).status_code, 403)
        self.client.force_login(self.other.user)
        self.assertEqual(self.client.get(detail).status_code, 404)
        with self.assertRaises(PermissionDenied):
            update_academic_reference(actor=self.other.user, student=self.student, values={})

    def test_enrollment_clears_superseded_values_and_keeps_admission_cohort(self):
        reference = self.update_reference(
            program_id=self.program.pk, admission_cohort_id=self.cohort.pk,
            year_of_study=6, expected_graduation_date=self.today + timedelta(days=365),
        )
        enrollment = self.enroll()
        reference.refresh_from_db()
        self.assertEqual(self.student.current_enrollment, enrollment)
        self.assertEqual(reference.admission_cohort, self.cohort)
        self.assertIsNone(reference.program)
        self.assertIsNone(reference.year_of_study)
        self.assertIsNone(reference.expected_graduation_date)
        self.assertTrue(LogEntry.objects.filter(
            object_id=str(reference.pk), change_message__contains="superseded",
        ).exists())
        with self.assertRaises(ValidationError):
            self.update_reference(program_id=self.program.pk)
        EnrollmentService.complete_enrollment(actor=self.admin, enrollment=enrollment, end_date=self.today)
        self.assertIsNone(self.student.current_enrollment)
        self.client.force_login(self.admin)
        detail = self.client.get(reverse("profiles:student-detail", args=[self.student.pk]))
        self.assertNotContains(detail, self.program.name)
        self.assertContains(detail, self.cohort.name)
        self.assertContains(detail, self.language.name)

    def test_language_restriction_and_transition_rollback(self):
        with self.assertRaises(ValidationError):
            self.update_reference(program_id=self.language.pk, year_of_study=2)
        reference = self.update_reference(program_id=self.program.pk)
        with patch(
            "apps.profiles.student.services.academic_reference_service._record_change",
            side_effect=RuntimeError("audit unavailable"),
        ), self.assertRaises(RuntimeError):
            self.enroll()
        reference.refresh_from_db()
        self.assertEqual(reference.program, self.program)
        self.assertFalse(self.student.enrollments.exists())

    def test_inactive_references_remain_visible_and_can_be_cleared(self):
        reference = self.update_reference(program_id=self.program.pk, admission_cohort_id=self.cohort.pk)
        Program.objects.filter(pk=self.program.pk).update(is_active=False)
        AcademicYear.objects.filter(pk=self.cohort.pk).update(is_active=False)
        self.client.force_login(self.admin)
        detail = self.client.get(reverse("profiles:student-detail", args=[self.student.pk]))
        self.assertContains(detail, self.program.name)
        self.assertContains(detail, self.cohort.name)
        with self.assertRaises(ValidationError):
            update_academic_reference(
                actor=self.admin, student=self.other, values={"program_id": self.program.pk},
            )
        self.update_reference(program_id=None, admission_cohort_id=None)
        reference.refresh_from_db()
        self.assertIsNone(reference.program_id)
        self.assertIsNone(reference.admission_cohort_id)

    def test_building_staff_and_manager_cannot_read_or_edit_academic_information(self):
        _, building = setup_catalog()
        for number, role in enumerate((Staff.Role.BUILDING_STAFF, Staff.Role.BUILDING_MANAGER), 1):
            user = User.objects.create_staff(date_of_birth=date(1989, 1, 1))
            user.is_claimed = True
            user.save(update_fields=["is_claimed"])
            Staff.objects.create(
                user=user, staff_id=f"A53STAFF{number}", first_name="Fictional", last_name="Staff",
                gender=self.gender, building=building, role=role, status=Staff.Status.ACTIVE,
            )
            self.client.force_login(user)
            detail = reverse("profiles:student-detail", args=[self.student.pk])
            self.assertIn(self.client.get(detail).status_code, {403, 404})
            edit = reverse("profiles:student-academic-reference", args=[self.student.pk])
            self.assertEqual(self.client.post(edit, {}).status_code, 403)
            self.assertEqual(self.client.get(reverse("profiles:catalog-import", args=["programs"])).status_code, 403)

    def test_reference_only_roster_creation_and_stale_update(self):
        content = (
            b"student_id,first_name,last_name,date_of_birth,gender,nationality,reference_program,admission_cohort\n"
            b"0000000103,New,Fictional,2004-01-01,M,GH,Fictional Exchange,Fictional intake\n"
        )
        batch = confirm(self.admin, stage(self.admin, content))
        process_next_row(batch.pk, self.admin)
        created = Student.objects.get(student_id="0000000103")
        self.assertFalse(created.enrollments.exists())
        self.assertEqual(created.academic_reference.program, self.program)
        self.assertEqual(created.academic_reference.admission_cohort, self.cohort)
        content = b"student_id,reference_year_of_study\n0000000101,7\n"
        batch = stage(self.admin, content, mode=ImportBatch.OperationMode.UPDATE_ONLY)
        batch = confirm(self.admin, batch)
        self.update_reference(year_of_study=4)
        process_next_row(batch.pk, self.admin)
        self.assertEqual(batch.rows.get().status, "FAILED")
        self.assertEqual(self.student.academic_reference.year_of_study, 4)

    def test_queued_a52_student_review_requires_a_fresh_preview(self):
        batch = confirm(self.admin, stage(
            self.admin, b"student_id,first_name\n0000000101,Changed\n",
            mode=ImportBatch.OperationMode.UPDATE_ONLY,
        ))
        batch.reviewed_configuration = configuration_digest(batch, student_contract=2)
        batch.save(update_fields=["reviewed_configuration"])
        process_next_row(batch.pk, self.admin)
        self.assertEqual(batch.rows.get().status, "FAILED")
        self.student.refresh_from_db()
        self.assertEqual(self.student.first_name, "Fictional")


class CatalogImportTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.admin = User.objects.create_superuser(email="catalog-a53@example.test", password="Fictional-A53")

    def preview(self, kind, *values):
        return preview_catalog_import(
            actor=self.admin, kind=kind,
            rows=[ImportRow(number, row) for number, row in enumerate(values, 2)],
        )

    def test_catalog_preview_and_confirm_over_http(self):
        self.client.force_login(self.admin)
        url = reverse("profiles:catalog-import", args=["academic-years"])
        response = self.client.post(url, {"catalog_file": SimpleUploadedFile(
            "years.csv", b"name,start_date,end_date\nFictional A53,2025-09-01,2026-08-31\n",
        )})
        self.assertContains(response, "CREATE")
        self.assertFalse(AcademicYear.objects.filter(name="Fictional A53").exists())
        self.assertRedirects(self.client.post(url, {
            "action": "confirm", "review": response.context["review"],
        }), reverse("profiles:academic-year-list"))
        self.assertFalse(AcademicYear.objects.get(name="Fictional A53").is_current)

    def test_catalog_conflict_duplicate_dependency_and_stale_evidence(self):
        department = Department.objects.create(code="ENG", name="Engineering")
        rows, token = self.preview(
            "departments", {"code": "ENG", "name": "Engineering"},
            {"code": "NEW", "name": "New Department"},
        )
        self.assertEqual([row.action for row in rows], ["SKIP", "CREATE"])
        department.name = "Engineering Department"
        department.save()
        with self.assertRaises(ConflictError):
            execute_catalog_import(actor=self.admin, kind="departments", token=token)
        self.assertFalse(Department.objects.filter(code="NEW").exists())
        rows, token = self.preview(
            "departments", {"code": "ENG", "name": "Engineering"},
            {"code": "DUP", "name": "One"}, {"code": "dup", "name": "Two"},
        )
        self.assertEqual([row.action for row in rows], ["CONFLICT", "INVALID", "INVALID"])
        self.assertIsNone(token)
        rows, token = self.preview("majors", {"code": "M", "name": "Major", "department_code": "MISSING"})
        self.assertEqual(rows[0].action, "INVALID")
        self.assertIsNone(token)
