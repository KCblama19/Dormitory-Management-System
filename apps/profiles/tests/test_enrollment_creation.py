"""Integration tests for administrative enrollment creation."""

from datetime import date
from unittest.mock import patch

from django.test import TestCase
from django.urls import reverse

from apps.accounts.models import User
from apps.core.exceptions import ValidationError
from apps.core.models.gender_model import Gender

from apps.profiles.academic_catalog.major_service import MajorService
from apps.profiles.academic_catalog.program_service import ProgramService

from apps.profiles.student.models.academic_year import AcademicYear
from apps.profiles.student.models.degree import Degree
from apps.profiles.student.models.department import Department
from apps.profiles.student.models.enrollment import StudentEnrollment
from apps.profiles.student.models.program import Program
from apps.profiles.student.models.student_models import Student

from apps.profiles.student.services.enrollment_service import (
    EnrollmentService,
)


class EnrollmentCreationTests(TestCase):
    """Verify enrollment forms, authorization and persisted results."""

    @classmethod
    def setUpTestData(cls):
        cls.admin = User.objects.create_superuser(
            email="enrollment-creation@example.com",
            password="EnrollmentTestPassword123!",
        )

        cls.gender, _ = Gender.objects.get_or_create(
            code="M",
            defaults={"name": "Male"},
        )

        cls.student = cls.create_student(
            student_id="0000000001",
            first_name="Amara",
        )

        cls.other_student = cls.create_student(
            student_id="0000000002",
            first_name="Daniel",
        )

        cls.staff = User.objects.create_staff(
            date_of_birth=date(1990, 1, 1),
        )

        cls.staff.is_claimed = True
        cls.staff.save(update_fields=["is_claimed"])

        department = Department.objects.create(
            code="CS",
            name="Computer Science",
        )

        degree = Degree.objects.create(
            code="BSC",
            name="Bachelor of Science",
            academic_level=Degree.AcademicLevel.UNDERGRADUATE,
        )

        major = MajorService.create(
            actor=cls.admin,
            code="SE",
            name="Software Engineering",
            department=department,
        )

        cls.program = ProgramService.create(
            actor=cls.admin,
            code="BSC-SE-EN",
            name="Software Engineering",
            program_type=Program.ProgramType.DEGREE,
            instruction_language=Program.InstructionLanguage.ENGLISH,
            degree=degree,
            major=major,
        )

        cls.language_program = ProgramService.create(
            actor=cls.admin,
            code="LANG-ZH",
            name="Chinese Language",
            program_type=Program.ProgramType.LANGUAGE,
            instruction_language=Program.InstructionLanguage.CHINESE,
            degree=None,
            major=None,
        )

        cls.academic_year = AcademicYear.objects.create(
            name="2026/2027",
            start_date=date(2026, 9, 1),
            end_date=date(2027, 8, 31),
            is_active=True,
            is_current=True,
        )

        cls.inactive_year = AcademicYear.objects.create(
            name="2025/2026",
            start_date=date(2025, 9, 1),
            end_date=date(2026, 8, 31),
            is_active=False,
            is_current=False,
        )

    @classmethod
    def create_student(
        cls,
        *,
        student_id: str,
        first_name: str,
    ) -> Student:
        user = User.objects.create_student(
            date_of_birth=date(2003, 4, 8),
        )

        user.is_claimed = True
        user.save(update_fields=["is_claimed"])

        return Student.objects.create(
            user=user,
            student_id=student_id,
            first_name=first_name,
            last_name="Example",
            gender=cls.gender,
            nationality="LR",
        )

    def setUp(self):
        self.client.force_login(self.admin)

        self.profile_url = reverse(
            "profiles:student-detail",
            args=[self.student.pk],
        )

        self.create_url = reverse(
            "profiles:student-enrollment-create",
            kwargs={"student_pk": self.student.pk},
        )

        self.global_create_url = reverse(
            "profiles:enrollment-create",
        )

    def enrollment_data(self, **overrides) -> dict:
        """Return valid submission data with optional field overrides."""
        data = {
            "student": self.student.pk,
            "academic_year": self.academic_year.pk,
            "program": self.program.pk,
            "year_of_study": "1",
            "start_date": "2026-09-01",
            "expected_graduation_date": "2030-06-30",
            "is_primary": "on",
        }

        data.update(overrides)

        return data

    def submit_enrollment(self, **overrides):
        return self.client.post(
            self.create_url,
            data=self.enrollment_data(**overrides),
        )

    # ---------------------------------------------------------
    # FORM PRESENTATION
    # ---------------------------------------------------------

    def test_profile_creation_form_binds_student_and_requires_explicit_cohort(self):
        response = self.client.get(self.create_url)

        self.assertEqual(response.status_code, 200)

        self.assertTemplateUsed(
            response,
            "profiles/enrollments/create.html",
        )

        form = response.context["form"]

        self.assertEqual(
            response.context["selected_student"],
            self.student,
        )

        self.assertTrue(
            form.fields["student"].disabled,
        )

        self.assertEqual(
            form.initial["student"],
            self.student.pk,
        )

        self.assertNotIn("academic_year", form.initial)
        self.assertTrue(form.fields["academic_year"].required)

        self.assertNotIn(
            "enrollment_status",
            form.fields,
        )

        self.assertNotIn(
            "end_date",
            form.fields,
        )

        self.assertContains(
            response,
            self.student.student_id,
        )

    def test_global_creation_form_allows_student_selection(self):
        response = self.client.get(self.global_create_url)

        self.assertEqual(response.status_code, 200)

        form = response.context["form"]

        self.assertFalse(
            form.fields["student"].disabled,
        )

        self.assertIsNone(
            response.context["selected_student"],
        )

    # ---------------------------------------------------------
    # CREATION AND PROFILE INTEGRATION
    # ---------------------------------------------------------

    def test_admin_creates_enrollment_from_student_profile(self):
        admission_status = self.student.admission_status
        eligibility_status = self.student.eligibility_status
        account_status = self.student.user.accountStatus

        response = self.submit_enrollment()

        self.assertRedirects(
            response,
            f"{self.profile_url}#academic-information",
            fetch_redirect_response=False,
        )

        enrollment = StudentEnrollment.objects.get(
            student=self.student,
        )

        self.assertEqual(
            enrollment.program,
            self.program,
        )

        self.assertEqual(
            enrollment.academic_year,
            self.academic_year,
        )

        self.assertEqual(
            enrollment.enrollment_status,
            StudentEnrollment.EnrollmentStatus.ACTIVE,
        )

        self.assertTrue(enrollment.is_primary)
        self.assertIsNone(enrollment.end_date)
        self.assertEqual(enrollment.year_of_study, 1)

        self.student.refresh_from_db()

        self.assertEqual(
            self.student.current_enrollment,
            enrollment,
        )

        self.assertEqual(
            self.student.admission_status,
            admission_status,
        )

        self.assertEqual(
            self.student.eligibility_status,
            eligibility_status,
        )

        self.assertEqual(
            self.student.user.accountStatus,
            account_status,
        )

        self.assertIsNone(
            self.student.current_campus_assignment,
        )

        profile = self.client.get(self.profile_url)

        self.assertEqual(profile.status_code, 200)

        self.assertEqual(
            profile.context["current_enrollment"],
            enrollment,
        )

    def test_global_creation_uses_selected_student(self):
        response = self.client.post(
            self.global_create_url,
            self.enrollment_data(
                student=self.other_student.pk,
            ),
        )

        self.assertEqual(response.status_code, 302)

        self.assertTrue(
            StudentEnrollment.objects.filter(
                student=self.other_student,
            ).exists(),
        )

        self.assertFalse(
            StudentEnrollment.objects.filter(
                student=self.student,
            ).exists(),
        )

    def test_scoped_creation_works_without_submitted_student(self):
        data = self.enrollment_data()
        data.pop("student")

        response = self.client.post(
            self.create_url,
            data,
        )

        self.assertEqual(response.status_code, 302)

        self.assertTrue(
            StudentEnrollment.objects.filter(
                student=self.student,
            ).exists(),
        )

    # ---------------------------------------------------------
    # TAMPERING AND AUTHORIZATION
    # ---------------------------------------------------------

    def test_submitted_student_cannot_override_route_student(self):
        response = self.submit_enrollment(
            student=self.other_student.pk,
        )

        self.assertEqual(response.status_code, 302)

        self.assertTrue(
            StudentEnrollment.objects.filter(
                student=self.student,
            ).exists(),
        )

        self.assertFalse(
            StudentEnrollment.objects.filter(
                student=self.other_student,
            ).exists(),
        )

    def test_submitted_lifecycle_fields_are_ignored(self):
        response = self.submit_enrollment(
            enrollment_status="COMPLETED",
            end_date="2027-06-30",
        )

        self.assertEqual(response.status_code, 302)

        enrollment = StudentEnrollment.objects.get(
            student=self.student,
        )

        self.assertEqual(
            enrollment.enrollment_status,
            StudentEnrollment.EnrollmentStatus.ACTIVE,
        )

        self.assertIsNone(enrollment.end_date)

    def test_students_cannot_create_enrollments(self):
        self.client.force_login(self.student.user)

        for url in (
            self.create_url,
            self.global_create_url,
        ):
            with self.subTest(url=url):
                self.assertEqual(
                    self.client.get(url).status_code,
                    403,
                )

                self.assertEqual(
                    self.client.post(
                        url,
                        self.enrollment_data(),
                    ).status_code,
                    403,
                )

        self.assertFalse(
            StudentEnrollment.objects.exists(),
        )

    def test_staff_cannot_create_enrollments(self):
        self.client.force_login(self.staff)

        self.assertEqual(
            self.client.get(self.create_url).status_code,
            403,
        )

        self.assertEqual(
            self.submit_enrollment().status_code,
            403,
        )

        self.assertFalse(
            StudentEnrollment.objects.exists(),
        )

    def test_anonymous_user_cannot_access_creation_form(self):
        self.client.logout()

        response = self.client.get(self.create_url)

        login_url = reverse("accounts:login")

        self.assertRedirects(
            response,
            f"{login_url}?next={self.create_url}",
            fetch_redirect_response=False,
        )

    def test_student_cannot_see_enrollment_creation_action(self):
        """Students can view their own academic records but cannot create them."""
        self.client.force_login(self.student.user)

        response = self.client.get(
            reverse("profiles:student-self"),
            follow=True,
        )

        # The self-profile route must resolve to the student's
        # own detail page before we inspect its rendered controls.
        self.assertRedirects(
            response,
            self.profile_url,
        )

        self.assertEqual(
            response.context["student"],
            self.student,
        )

        self.assertFalse(
            response.context["can_create_enrollment"],
        )

        self.assertNotContains(
            response,
            self.create_url,
        )

        self.assertNotContains(
            response,
            "Add enrollment",
        )
        
    def test_admin_sees_enrollment_creation_action(self):
        response = self.client.get(self.profile_url)

        self.assertContains(
            response,
            self.create_url,
        )

    # ---------------------------------------------------------
    # ACADEMIC VALIDATION
    # ---------------------------------------------------------

    def test_duplicate_primary_enrollment_is_rejected(self):
        self.assertEqual(
            self.submit_enrollment().status_code,
            302,
        )

        response = self.submit_enrollment()

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context["form"].errors)

        self.assertEqual(
            StudentEnrollment.objects.filter(
                student=self.student,
            ).count(),
            1,
        )

    def test_non_primary_enrollment_is_permitted(self):
        self.assertEqual(
            self.submit_enrollment().status_code,
            302,
        )

        response = self.submit_enrollment(
            is_primary="",
        )

        self.assertEqual(response.status_code, 302)

        enrollments = StudentEnrollment.objects.filter(
            student=self.student,
        )

        self.assertEqual(enrollments.count(), 2)

        self.assertEqual(
            enrollments.primary_active().count(),
            1,
        )

    def test_inactive_academic_year_is_rejected(self):
        response = self.submit_enrollment(
            academic_year=self.inactive_year.pk,
        )

        self.assertEqual(response.status_code, 200)

        self.assertIn(
            "academic_year",
            response.context["form"].errors,
        )

        self.assertFalse(
            StudentEnrollment.objects.exists(),
        )

    def test_service_rechecks_academic_year_availability(self):
        # Keep the original Python instance active while changing
        # the authoritative database record.
        AcademicYear.objects.filter(
            pk=self.academic_year.pk,
        ).update(
            is_active=False,
            is_current=False,
        )

        with self.assertRaises(ValidationError) as error:
            EnrollmentService.create_enrollment(
                actor=self.admin,
                student=self.student,
                program=self.program,
                academic_year=self.academic_year,
                start_date=date(2026, 9, 1),
                require_active_year=True,
            )

        self.assertIn(
            "academic_year",
            error.exception.message,
        )

        self.assertFalse(
            StudentEnrollment.objects.exists(),
        )

    def test_inactive_program_is_rejected(self):
        ProgramService.set_active(
            actor=self.admin,
            program=self.program,
            is_active=False,
        )

        response = self.submit_enrollment()

        self.assertEqual(response.status_code, 200)

        self.assertIn(
            "program",
            response.context["form"].errors,
        )

        self.assertFalse(
            StudentEnrollment.objects.exists(),
        )

    def test_language_program_rejects_year_of_study(self):
        response = self.submit_enrollment(
            program=self.language_program.pk,
            year_of_study="1",
        )

        self.assertEqual(response.status_code, 200)

        self.assertIn(
            "year_of_study",
            response.context["form"].errors,
        )

        self.assertFalse(
            StudentEnrollment.objects.exists(),
        )

    def test_language_program_accepts_blank_year_of_study(self):
        response = self.submit_enrollment(
            program=self.language_program.pk,
            year_of_study="",
        )

        self.assertEqual(response.status_code, 302)

        enrollment = StudentEnrollment.objects.get(
            student=self.student,
        )

        self.assertEqual(
            enrollment.program,
            self.language_program,
        )

        self.assertIsNone(enrollment.year_of_study)

    def test_expected_graduation_must_follow_start_date(self):
        response = self.submit_enrollment(
            expected_graduation_date="2026-08-01",
        )

        self.assertEqual(response.status_code, 200)

        self.assertIn(
            "expected_graduation_date",
            response.context["form"].errors,
        )

        self.assertFalse(
            StudentEnrollment.objects.exists(),
        )
        
    # ---------------------------------------------------------
    # ACADEMIC PROGRESSION
    # ---------------------------------------------------------

    def create_progression_source(self, **overrides):
        """Create the student's existing academic enrollment."""
        data = {
            "actor": self.admin,
            "student": self.student,
            "program": self.program,
            "academic_year": self.academic_year,
            "start_date": date(2026, 9, 1),
            "year_of_study": 1,
        }

        data.update(overrides)

        return EnrollmentService.create_enrollment(**data)

    def create_later_academic_year(self):
        return AcademicYear.objects.create(
            name="2027/2028",
            start_date=date(2027, 9, 1),
            end_date=date(2028, 8, 31),
            is_active=True,
            is_current=False,
        )

    def progression_url(self, enrollment):
        return reverse(
            "profiles:enrollment-progress",
            args=[enrollment.pk],
        )

    def progression_data(self, later_year, **overrides):
        data = self.enrollment_data(
            academic_year=later_year.pk,
            start_date="2027-09-01",
            year_of_study="2",
        )

        data.update(overrides)

        return data

    def test_progression_form_suggests_available_later_year(self):
        source = self.create_progression_source()
        later_year = self.create_later_academic_year()

        response = self.client.get(
            self.progression_url(source),
        )

        self.assertEqual(response.status_code, 200)

        self.assertEqual(
            response.context["source_enrollment"],
            source,
        )

        form = response.context["form"]

        self.assertTrue(form.fields["student"].disabled)

        self.assertEqual(
            form.initial["student"],
            self.student.pk,
        )

        self.assertEqual(
            form.initial["academic_year"],
            later_year.pk,
        )

        self.assertEqual(
            form.initial["program"],
            self.program.pk,
        )

        self.assertNotIn(
            self.academic_year,
            form.fields["academic_year"].queryset,
        )

        self.assertContains(response, "Previous enrollment")

    @patch("apps.profiles.student.services.enrollment_service.timezone.localdate", return_value=date(2027, 9, 1))
    def test_progression_preserves_enrollment_and_records_academic_history(self, localdate):
        source = self.create_progression_source()
        later_year = self.create_later_academic_year()
        response = self.client.post(self.progression_url(source), self.progression_data(later_year))
        self.assertEqual(response.status_code, 302)
        source.refresh_from_db()
        self.assertEqual(StudentEnrollment.objects.filter(student=self.student).count(), 1)
        self.assertEqual(source.academic_year, self.academic_year)
        self.assertEqual(source.start_date, date(2026, 9, 1))
        self.assertEqual(source.year_of_study, 2)
        change = source.progressions.get()
        self.assertEqual((change.previous_year_of_study, change.year_of_study), (1, 2))
        self.assertEqual(change.academic_year, later_year)
        self.assertEqual(change.recorded_by, self.admin)

    @patch("apps.profiles.student.services.enrollment_service.timezone.localdate", return_value=date(2027, 9, 1))
    def test_progression_does_not_change_current_academic_year(self, localdate):
        source = self.create_progression_source()
        later_year = self.create_later_academic_year()

        EnrollmentService.create_progression(
            actor=self.admin,
            source_enrollment=source,
            program=self.program,
            academic_year=later_year,
            start_date=date(2027, 9, 1),
            year_of_study=2,
        )

        self.academic_year.refresh_from_db()
        later_year.refresh_from_db()

        self.assertTrue(self.academic_year.is_current)
        self.assertFalse(later_year.is_current)

        self.assertEqual(
            self.student.current_enrollment,
            source,
        )

    def test_progression_rejects_same_academic_year(self):
        source = self.create_progression_source()

        response = self.client.post(
            self.progression_url(source),
            self.enrollment_data(is_primary=""),
        )

        self.assertEqual(response.status_code, 200)

        self.assertIn(
            "academic_year",
            response.context["form"].errors,
        )

        self.assertEqual(
            StudentEnrollment.objects
            .for_student(self.student)
            .count(),
            1,
        )

    def test_service_rejects_earlier_academic_year(self):
        source = self.create_progression_source()

        AcademicYear.objects.filter(
            pk=self.inactive_year.pk,
        ).update(is_active=True)

        with self.assertRaises(ValidationError) as error:
            EnrollmentService.create_progression(
                actor=self.admin,
                source_enrollment=source,
                program=self.program,
                academic_year=self.inactive_year,
                start_date=date(2025, 9, 1),
                year_of_study=1,
                is_primary=False,
            )

        self.assertIn(
            "academic_year",
            error.exception.message,
        )

    @patch("apps.profiles.student.services.enrollment_service.timezone.localdate", return_value=date(2027, 9, 1))
    def test_progression_cannot_override_student_ownership(self, localdate):
        source = self.create_progression_source()
        later_year = self.create_later_academic_year()

        response = self.client.post(
            self.progression_url(source),
            self.progression_data(
                later_year,
                student=self.other_student.pk,
            ),
        )

        self.assertEqual(response.status_code, 302)

        self.assertTrue(
            StudentEnrollment.objects.filter(
                student=self.student,
                progressions__academic_year=later_year,
            ).exists(),
        )

        self.assertFalse(
            StudentEnrollment.objects.filter(
                student=self.other_student,
                progressions__academic_year=later_year,
            ).exists(),
        )

    @patch("apps.profiles.student.services.enrollment_service.timezone.localdate", return_value=date(2027, 9, 1))
    def test_student_can_repeat_year_without_automatic_increment(self, localdate):
        source = self.create_progression_source()
        later_year = self.create_later_academic_year()

        response = self.client.post(
            self.progression_url(source),
            self.progression_data(
                later_year,
                year_of_study="1",
            ),
        )

        self.assertEqual(response.status_code, 302)

        enrollment = StudentEnrollment.objects.get(
            student=self.student,
            progressions__academic_year=later_year,
        )

        self.assertEqual(enrollment.year_of_study, 1)

    def test_completed_language_student_can_progress_to_degree(self):
        source = self.create_progression_source(
            program=self.language_program,
            year_of_study=None,
        )

        EnrollmentService.complete_enrollment(
            actor=self.admin,
            enrollment=source,
            end_date=date(2027, 6, 30),
        )

        later_year = self.create_later_academic_year()

        response = self.client.post(
            self.progression_url(source),
            self.progression_data(
                later_year,
                program=self.program.pk,
                year_of_study="1",
            ),
        )

        self.assertEqual(response.status_code, 302)

        enrollment = StudentEnrollment.objects.get(
            student=self.student,
            academic_year=later_year,
        )

        source.refresh_from_db()

        self.assertEqual(source.program, self.language_program)
        self.assertIsNone(source.year_of_study)

        self.assertEqual(
            source.enrollment_status,
            StudentEnrollment.EnrollmentStatus.COMPLETED,
        )

        self.assertEqual(enrollment.program, self.program)
        self.assertEqual(enrollment.year_of_study, 1)
        self.assertTrue(enrollment.is_primary)

    def test_progression_requires_later_start_date(self):
        source = self.create_progression_source()
        later_year = self.create_later_academic_year()

        response = self.client.post(
            self.progression_url(source),
            self.progression_data(
                later_year,
                start_date=source.start_date.isoformat(),
            ),
        )

        self.assertEqual(response.status_code, 200)

        self.assertIn(
            "start_date",
            response.context["form"].errors,
        )

    def test_progression_requires_administrative_authorization(self):
        source = self.create_progression_source()
        later_year = self.create_later_academic_year()

        for actor in (self.student.user, self.staff):
            with self.subTest(actor=actor.account_type):
                self.client.force_login(actor)

                response = self.client.get(
                    self.progression_url(source),
                )

                self.assertEqual(response.status_code, 403)

                response = self.client.post(
                    self.progression_url(source),
                    self.progression_data(later_year),
                )

                self.assertEqual(response.status_code, 403)

        self.assertEqual(
            StudentEnrollment.objects
            .for_student(self.student)
            .count(),
            1,
        )
