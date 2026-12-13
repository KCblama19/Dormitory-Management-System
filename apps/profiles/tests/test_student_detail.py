"""Integration tests for the read-only student profile workspace."""

from datetime import date, datetime, timezone as datetime_timezone

from django.test import TestCase, override_settings, Client
from django.utils import timezone
from django.urls import reverse
from unittest.mock import patch

from django.contrib.admin.models import ADDITION, LogEntry
from django.contrib.contenttypes.models import ContentType
from django.db import IntegrityError
from django.db.models.deletion import ProtectedError

from apps.bookings.models.roommates_models import RoommateGroup
from apps.core.exceptions import ConflictError, PermissionDenied
from apps.profiles.student.services.student_service import StudentService

from apps.accounts.models import User
from apps.core.models.gender_model import Gender
from apps.profiles.student.models.student_models import Student

from apps.profiles.student.models.academic_year import AcademicYear
from apps.profiles.student.models.degree import Degree
from apps.profiles.student.models.department import Department
from apps.profiles.student.models.enrollment import StudentEnrollment
from apps.profiles.student.models.major import Major
from apps.profiles.student.models.program import Program
from apps.profiles.views.student.student_views import StudentDetailView

from apps.accommodations.tests import make_hierarchy
from apps.profiles.student.services.building_placement_service import (
    BuildingPlacementService,
)
from apps.accommodations.models import Campus
from apps.core.templatetags.workspace_tags import format_campus_arrival
from apps.profiles.student.models.campus_assignment import StudentAssignCampus
from apps.university.models import University


class StudentDetailTests(TestCase):
    """Verify profile presentation, privacy and role-aware navigation."""

    @classmethod
    def setUpTestData(cls):

        cls.admin = User.objects.create_superuser(
            email="detail-admin@example.com",
            password="DetailTestPassword123!",
        )

        cls.gender, _ = Gender.objects.get_or_create(
            code="M",
            defaults={"name": "Male"},
        )

        cls.student = cls.create_student(
            student_id="2026000001",
            first_name="Amara",
            middle_name="James",
            last_name="Mensah",
            email="amara@example.com",
            phone_number="+8613800000001",
            bio="Interested in computer science and technology.",
        )

        cls.other_student = cls.create_student(
            student_id="2026000002",
            first_name="Daniel",
            last_name="Kamara",
        )

        cls.staff = User.objects.create_staff(
            date_of_birth=date(1990, 1, 1),
        )

        cls.staff.is_claimed = True
        cls.staff.save(update_fields=["is_claimed"])

    @classmethod
    def create_student(
        cls,
        *,
        student_id: str,
        first_name: str,
        last_name: str,
        middle_name: str = "",
        email: str | None = None,
        phone_number: str | None = None,
        bio: str = "",
    ) -> Student:
        """Create an account and its associated student profile."""

        user = User.objects.create_student(
            date_of_birth=date(2003, 4, 8),
        )

        user.email = email
        user.phone_number = phone_number
        user.is_claimed = True

        user.save(
            update_fields=[
                "email",
                "phone_number",
                "is_claimed",
            ],
        )

        return Student.objects.create(
            user=user,
            student_id=student_id,
            first_name=first_name,
            middle_name=middle_name,
            last_name=last_name,
            nationality="LR",
            gender=cls.gender,
            admission_status=Student.AdmissionStatus.ACCEPTED,
            eligibility_status=Student.EligibilityStatus.ELIGIBLE,
            bio=bio,
        )

    def setUp(self):

        self.detail_url = reverse(
            "profiles:student-detail",
            args=[self.student.pk],
        )

        self.other_detail_url = reverse(
            "profiles:student-detail",
            args=[self.other_student.pk],
        )

    # ---------------------------------------------------------
    # AUTHORIZATION
    # ---------------------------------------------------------

    def test_anonymous_profile_access_redirects_to_login(self):

        response = self.client.get(self.detail_url)

        self.assertRedirects(
            response,
            f"{reverse('accounts:login')}?next={self.detail_url}",
            fetch_redirect_response=False,
        )

    def test_admin_can_view_any_student_profile(self):

        self.client.force_login(self.admin)

        for url, expected_student in (
            (self.detail_url, self.student),
            (self.other_detail_url, self.other_student),
        ):
            with self.subTest(student=expected_student.student_id):

                response = self.client.get(url)

                self.assertEqual(response.status_code, 200)

                self.assertEqual(
                    response.context["student"],
                    expected_student,
                )

                self.assertTrue(
                    response.context["can_manage_student"]
                )

                self.assertContains(response, "All students")

    def test_student_can_view_own_profile(self):

        self.client.force_login(self.student.user)

        response = self.client.get(self.detail_url)

        self.assertEqual(response.status_code, 200)

        self.assertFalse(
            response.context["can_manage_student"]
        )

        self.assertTrue(
            response.context["can_edit_student"]
        )

        self.assertContains(
            response,
            self.student.full_name,
        )

        # An ordinary student should not receive a shortcut
        # to the administrative student directory.
        self.assertNotContains(response, "All students")

    def test_student_cannot_access_another_profile(self):

        self.client.force_login(self.student.user)

        response = self.client.get(self.other_detail_url)

        self.assertEqual(response.status_code, 404)

    def test_staff_cannot_access_student_profile(self):

        self.client.force_login(self.staff)

        response = self.client.get(self.detail_url)

        self.assertEqual(response.status_code, 403)

    # ---------------------------------------------------------
    # PROFILE PRESENTATION
    # ---------------------------------------------------------

    def test_profile_uses_shared_workspace_components(self):

        self.client.force_login(self.admin)

        response = self.client.get(self.detail_url)

        templates = (
            "layouts/workspace.html",
            "profiles/students/detail.html",
            "profiles/students/includes/profile_header.html",
            "profiles/students/includes/personal_information.html",
            "profiles/students/includes/contact_information.html",
            "profiles/students/includes/current_enrollment.html",
            "profiles/students/includes/current_campus.html",
            "includes/detail_field.html",
        )

        for template in templates:
            with self.subTest(template=template):
                self.assertTemplateUsed(response, template)

    def test_profile_displays_personal_and_contact_information(self):

        self.client.force_login(self.admin)

        response = self.client.get(self.detail_url)

        values = (
            self.student.full_name,
            self.student.student_id,
            self.student.first_name,
            self.student.middle_name,
            self.student.last_name,
            self.student.gender.name,
            self.student.nationality.name,
            self.student.user.email,
            self.student.user.phone_number,
            self.student.bio,
        )

        for value in values:
            with self.subTest(value=value):
                self.assertContains(response, value)

    def test_profile_displays_missing_information_explicitly(self):

        self.client.force_login(self.admin)

        response = self.client.get(self.other_detail_url)

        self.assertContains(response, "Not recorded")
        self.assertContains(response, "Not provided")
        self.assertContains(response, "No biography provided.")

    def test_profile_handles_missing_academic_records(self):

        self.client.force_login(self.admin)

        response = self.client.get(self.detail_url)

        self.assertIsNone(
            response.context["current_enrollment"]
        )

        self.assertIsNone(
            response.context["current_campus_assignment"]
        )

        self.assertContains(
            response,
            "No academic information recorded",
        )

        self.assertContains(
            response,
            "No current campus placement",
        )

    def test_profile_displays_independent_status_categories(self):

        self.client.force_login(self.admin)

        response = self.client.get(self.detail_url)

        for text in (
            "University admission",
            "Housing eligibility",
            "Authentication account",
            "Accepted",
            "Eligible",
            "Active",
            "Claimed",
        ):
            with self.subTest(text=text):
                self.assertContains(response, text)

    def test_student_biography_is_html_escaped(self):
        """Student-provided text must not become executable markup."""

        self.student.bio = "<script>alert(1)</script>"

        self.student.save(
            update_fields=["bio", "updated_at"],
        )

        self.client.force_login(self.admin)

        response = self.client.get(self.detail_url)

        self.assertContains(
            response,
            "&lt;script&gt;alert(1)&lt;/script&gt;",
        )

        self.assertNotContains(
            response,
            "<script>alert(1)</script>",
        )

    # ---------------------------------------------------------
    # NAVIGATION
    # ---------------------------------------------------------

    def test_student_receives_my_profile_navigation(self):

        self.client.force_login(self.student.user)

        response = self.client.get(self.detail_url)

        self.assertContains(
            response,
            reverse("profiles:student-self"),
        )

        self.assertContains(response, "My profile")

    def test_self_profile_route_resolves_to_authenticated_student(self):

        self.client.force_login(self.student.user)

        response = self.client.get(
            reverse("profiles:student-self"),
        )

        self.assertRedirects(
            response,
            self.detail_url,
        )

    def test_administrator_does_not_receive_student_self_navigation(self):

        self.client.force_login(self.admin)

        response = self.client.get(self.detail_url)

        self.assertNotContains(
            response,
            reverse("profiles:student-self"),
        )

    def test_profile_sections_have_navigation_targets(self):

        self.client.force_login(self.admin)

        response = self.client.get(self.detail_url)

        sections = (
            "personal-information",
            "contact-information",
            "account-information",
            "profile-readiness",
            "academic-information",
            "enrollment-history",
            "campus-information",
            "campus-history",
        )

        for section in sections:
            with self.subTest(section=section):

                self.assertContains(
                    response,
                    f'href="#{section}"',
                )

                self.assertContains(
                    response,
                    f'id="{section}"',
                )
                
    
    def create_academic_records(self):
        """Create degree and non-degree programs for profile tests."""

        department = Department.objects.create(
            code="COMP",
            name="School of Computer Science",
        )

        major = Major.objects.create(
            code="CS",
            name="Computer Science",
            department=department,
        )

        degree = Degree.objects.create(
            code="BSC",
            name="Bachelor of Science",
            academic_level=Degree.AcademicLevel.UNDERGRADUATE,
            duration_years=4,
        )

        degree_program = Program.objects.create(
            code="BSC-CS-EN",
            name="Computer Science and Technology",
            program_type=Program.ProgramType.DEGREE,
            instruction_language=Program.InstructionLanguage.ENGLISH,
            degree=degree,
            major=major,
        )

        language_program = Program.objects.create(
            code="LANG-ZH",
            name="Chinese Language",
            program_type=Program.ProgramType.LANGUAGE,
            instruction_language=Program.InstructionLanguage.CHINESE,
        )

        current_year = AcademicYear.objects.create(
            name="2026/2027",
            start_date=date(2026, 9, 1),
            end_date=date(2027, 8, 31),
            is_active=True,
            is_current=True,
        )

        previous_year = AcademicYear.objects.create(
            name="2025/2026",
            start_date=date(2025, 9, 1),
            end_date=date(2026, 8, 31),
            is_active=False,
            is_current=False,
        )

        return (
            degree_program,
            language_program,
            current_year,
            previous_year,
        )

    def create_enrollment(
        self,
        *,
        program,
        academic_year,
        student=None,
        **overrides,
    ) -> StudentEnrollment:
        """Create a valid enrollment for a profile rendering test."""

        values = {
            "student": student or self.student,
            "program": program,
            "academic_year": academic_year,
            "start_date": academic_year.start_date,
            "is_primary": True,
            "enrollment_status": (
                StudentEnrollment.EnrollmentStatus.ACTIVE
            ),
            **overrides,
        }

        enrollment = StudentEnrollment(**values)

        # Test fixtures should follow the same model validation
        # rules as records created by the application services.
        enrollment.full_clean()
        enrollment.save()

        return enrollment
    
    
    def test_current_degree_enrollment_displays_academic_structure(self):

        program, _, year, _ = self.create_academic_records()

        enrollment = self.create_enrollment(
            program=program,
            academic_year=year,
            year_of_study=4,
            expected_graduation_date=date(2027, 6, 30),
        )

        self.client.force_login(self.admin)

        response = self.client.get(self.detail_url)

        self.assertEqual(response.status_code, 200)

        self.assertEqual(
            response.context["current_enrollment"],
            enrollment,
        )

        values = (
            program.name,
            program.code,
            program.degree.name,
            program.degree.get_academic_level_display(),
            program.major.name,
            program.major.department.name,
            program.get_instruction_language_display(),
            "Expected graduation date",
            "30 June 2027",
        )

        for value in values:
            with self.subTest(value=value):
                self.assertContains(response, value)

    def test_language_enrollment_handles_optional_relationships(self):

        _, program, year, _ = self.create_academic_records()

        enrollment = self.create_enrollment(
            program=program,
            academic_year=year,
        )

        self.client.force_login(self.admin)

        response = self.client.get(self.detail_url)

        self.assertEqual(response.status_code, 200)

        self.assertEqual(
            response.context["current_enrollment"],
            enrollment,
        )

        self.assertContains(response, program.name)
        self.assertContains(response, "Not applicable")

        self.assertIsNone(program.degree_id)
        self.assertIsNone(program.major_id)
        self.assertIsNone(enrollment.year_of_study)

    def test_previous_active_enrollment_remains_current(self):
        """
        An active primary enrollment remains effective even when
        its original academic year is no longer current or active.
        """
        program, _, _, previous_year = (
            self.create_academic_records()
        )

        enrollment = self.create_enrollment(
            program=program,
            academic_year=previous_year,
            year_of_study=3,
        )

        self.client.force_login(self.admin)

        response = self.client.get(self.detail_url)

        self.assertEqual(response.status_code, 200)

        self.assertEqual(
            response.context["current_enrollment"],
            enrollment,
        )

        self.assertContains(response, program.name)

        self.assertEqual(
            list(response.context["enrollment_page"]),
            [enrollment],
        )

        enrollment.refresh_from_db()

        self.assertEqual(
            enrollment.enrollment_status,
            StudentEnrollment.EnrollmentStatus.ACTIVE,
        )

        self.assertEqual(
            enrollment.academic_year,
            previous_year,
        )

        self.assertIsNone(enrollment.end_date)

    def test_deactivated_program_remains_visible_in_academic_record(self):

        program, _, year, _ = self.create_academic_records()

        enrollment = self.create_enrollment(
            program=program,
            academic_year=year,
            year_of_study=4,
        )

        program.is_active = False
        program.save(update_fields=["is_active"])

        self.client.force_login(self.admin)

        response = self.client.get(self.detail_url)

        self.assertEqual(
            response.context["current_enrollment"],
            enrollment,
        )

        self.assertContains(response, program.name)

        self.assertContains(
            response,
            "This program has been deactivated",
        )

        enrollment.refresh_from_db()

        self.assertEqual(
            enrollment.enrollment_status,
            StudentEnrollment.EnrollmentStatus.ACTIVE,
        )
        
    
    def test_enrollment_history_includes_all_lifecycle_statuses(self):

        program, _, year, previous_year = (
            self.create_academic_records()
        )

        current = self.create_enrollment(
            program=program,
            academic_year=year,
            year_of_study=4,
        )

        expected_records = [current]

        statuses = (
            StudentEnrollment.EnrollmentStatus.COMPLETED,
            StudentEnrollment.EnrollmentStatus.WITHDRAWN,
            StudentEnrollment.EnrollmentStatus.SUSPENDED,
            StudentEnrollment.EnrollmentStatus.DEFERRED,
        )

        for status in statuses:

            end_date = (
                date(2026, 6, 30)
                if status in {
                    StudentEnrollment.EnrollmentStatus.COMPLETED,
                    StudentEnrollment.EnrollmentStatus.WITHDRAWN,
                }
                else None
            )

            enrollment = self.create_enrollment(
                program=program,
                academic_year=previous_year,
                enrollment_status=status,
                year_of_study=3,
                is_primary=False,
                end_date=end_date,
            )

            expected_records.append(enrollment)

        self.client.force_login(self.admin)

        response = self.client.get(self.detail_url)

        records = list(response.context["enrollment_page"])

        self.assertCountEqual(records, expected_records)
        self.assertEqual(records[0], current)

        for enrollment in expected_records:
            with self.subTest(status=enrollment.enrollment_status):
                self.assertContains(
                    response,
                    enrollment.get_enrollment_status_display(),
                )

    def test_enrollment_history_is_scoped_to_selected_student(self):

        program, other_program, year, _ = (
            self.create_academic_records()
        )

        own_enrollment = self.create_enrollment(
            program=program,
            academic_year=year,
            year_of_study=4,
        )

        self.create_enrollment(
            student=self.other_student,
            program=other_program,
            academic_year=year,
        )

        self.client.force_login(self.student.user)

        response = self.client.get(self.detail_url)

        self.assertEqual(response.status_code, 200)

        self.assertEqual(
            list(response.context["enrollment_page"]),
            [own_enrollment],
        )

        self.assertNotContains(
            response,
            other_program.name,
        )

    def test_enrollment_history_empty_state(self):

        self.client.force_login(self.admin)

        response = self.client.get(self.detail_url)

        self.assertEqual(
            response.context["enrollment_page"].paginator.count,
            0,
        )

        self.assertContains(response, "No enrollment records")

    def test_enrollment_history_is_paginated(self):

        program, _, year, _ = self.create_academic_records()

        expected_ids = set()

        for index in range(11):

            enrollment = self.create_enrollment(
                program=program,
                academic_year=year,
                start_date=date(2026, 9, index + 1),
                is_primary=False,
            )

            expected_ids.add(enrollment.pk)

        self.client.force_login(self.admin)

        response = self.client.get(self.detail_url)

        first_page = response.context["enrollment_page"]

        self.assertEqual(first_page.paginator.count, 11)
        self.assertEqual(len(first_page.object_list), 10)

        self.assertContains(response, "enrollment_page=2")

        self.assertContains(
            response,
            "#enrollment-history",
        )

        response = self.client.get(
            self.detail_url,
            {"enrollment_page": 2},
        )

        second_page = response.context["enrollment_page"]

        self.assertEqual(len(second_page.object_list), 1)

        first_ids = {
            enrollment.pk for enrollment in first_page
        }

        second_ids = {
            enrollment.pk for enrollment in second_page
        }

        self.assertFalse(first_ids.intersection(second_ids))

        self.assertEqual(
            first_ids.union(second_ids),
            expected_ids,
        )

    def test_invalid_enrollment_page_falls_back_to_first_page(self):

        self.client.force_login(self.admin)

        response = self.client.get(
            self.detail_url,
            {"enrollment_page": "invalid"},
        )

        self.assertEqual(response.status_code, 200)

        self.assertEqual(
            response.context["enrollment_page"].number,
            1,
        )
        
    
    def test_current_enrollment_loads_academic_structure_in_one_query(self):

        program, _, year, _ = self.create_academic_records()

        self.create_enrollment(
            program=program,
            academic_year=year,
            year_of_study=4,
        )

        with self.assertNumQueries(1):

            enrollment = self.student.current_enrollment

            self.assertIsNotNone(enrollment)

            _ = enrollment.program.name
            _ = enrollment.program.degree.name
            _ = enrollment.program.major.name
            _ = enrollment.program.major.department.name
            _ = enrollment.academic_year.name

    def test_enrollment_history_loads_related_records_in_one_query(self):

        program, _, year, _ = self.create_academic_records()

        for index in range(3):

            self.create_enrollment(
                program=program,
                academic_year=year,
                is_primary=False,
                start_date=date(2026, 9, index + 1),
            )

        view = StudentDetailView()
        view.object = self.student

        with self.assertNumQueries(1):

            records = list(view.get_enrollment_records())

            for enrollment in records:

                _ = enrollment.program.name
                _ = enrollment.program.code
                _ = enrollment.academic_year.name

        self.assertEqual(len(records), 3)
        
    def create_campuses(self) -> tuple[Campus, Campus]:
        """Create two campuses for placement and transfer history tests."""

        university = University.objects.create(
            code="UNI",
            name="Test University",
        )

        main_campus = Campus.objects.create(
            university=university,
            code="MAIN",
            name="Main Campus",
            address="University Road",
            city="Taiyuan",
            province="Shanxi",
            country="CN",
            timezone="Asia/Shanghai",
        )

        second_campus = Campus.objects.create(
            university=university,
            code="SECOND",
            name="Second Campus",
            address="Campus Road",
            city="Taiyuan",
            province="Shanxi",
            country="CN",
            timezone="Asia/Shanghai",
        )

        return main_campus, second_campus

    def create_placement(
        self,
        *,
        campus,
        academic_year,
        student=None,
        **overrides,
    ) -> StudentAssignCampus:
        """Create a validated placement record for profile tests."""

        values = {
            "student": student or self.student,
            "campus": campus,
            "academic_year": academic_year,
            "start_date": academic_year.start_date,
            "status": StudentAssignCampus.AssignmentStatus.ACTIVE,
            **overrides,
        }

        placement = StudentAssignCampus(**values)
        placement.full_clean()
        placement.save()

        return placement
    
    
    @override_settings(USE_TZ=True)
    def test_current_campus_displays_local_arrival_time(self):

        _, _, year, _ = self.create_academic_records()
        campus, _ = self.create_campuses()

        arrival = datetime(
            2026, 9, 3, 1, 15, 29,
            tzinfo=datetime_timezone.utc,
        )

        placement = self.create_placement(
            campus=campus,
            academic_year=year,
            campus_arrival_date=arrival,
            reason="Initial academic campus placement",
        )

        self.client.force_login(self.admin)

        # The request timezone must not override the timezone
        # of the campus associated with the placement.
        with timezone.override("UTC"):
            response = self.client.get(self.detail_url)

        self.assertEqual(response.status_code, 200)

        self.assertEqual(
            response.context["current_campus_assignment"],
            placement,
        )

        self.assertContains(response, campus.name)
        self.assertContains(response, "09:15:29")
        self.assertContains(response, "UTC+8")
        self.assertContains(response, "Actual campus arrival")
        self.assertContains(response, placement.reason)


    def test_campus_history_includes_all_placement_statuses(self):

        _, _, year, previous_year = self.create_academic_records()

        main_campus, second_campus = self.create_campuses()

        status = StudentAssignCampus.AssignmentStatus

        transferred = self.create_placement(
            campus=second_campus,
            academic_year=previous_year,
            status=status.TRANSFERRED,
            end_date=date(2026, 2, 1),
        )

        ended = self.create_placement(
            campus=main_campus,
            academic_year=previous_year,
            status=status.ENDED,
            start_date=date(2026, 2, 1),
            end_date=date(2026, 8, 31),
        )

        current = self.create_placement(
            campus=main_campus,
            academic_year=year,
        )

        self.client.force_login(self.admin)

        response = self.client.get(self.detail_url)

        self.assertEqual(
            list(response.context["campus_page"]),
            [current, ended, transferred],
        )

        self.assertContains(response, "Transferred")
        self.assertContains(response, "Ended")
        self.assertContains(response, "Active")
        self.assertContains(response, "Current campus placement")


    def test_previous_active_placement_remains_current(self):
        """
        An effective campus placement must survive academic-year
        changes until an authorized operation ends or transfers it.
        """
        _, _, _, previous_year = (
            self.create_academic_records()
        )

        campus, _ = self.create_campuses()

        placement = self.create_placement(
            campus=campus,
            academic_year=previous_year,
        )

        self.client.force_login(self.admin)

        response = self.client.get(self.detail_url)

        self.assertEqual(response.status_code, 200)

        self.assertEqual(
            response.context["current_campus_assignment"],
            placement,
        )

        self.assertEqual(
            list(response.context["campus_page"]),
            [placement],
        )

        self.assertContains(response, campus.name)

        placement.refresh_from_db()

        self.assertEqual(
            placement.status,
            StudentAssignCampus.AssignmentStatus.ACTIVE,
        )

        self.assertEqual(
            placement.academic_year,
            previous_year,
        )

        self.assertIsNone(placement.end_date)


    def test_inactive_campus_does_not_erase_existing_placement(self):

        _, _, year, _ = self.create_academic_records()

        campus, _ = self.create_campuses()

        placement = self.create_placement(
            campus=campus,
            academic_year=year,
        )

        campus.is_active = False
        campus.save(update_fields=["is_active"])

        self.client.force_login(self.admin)

        response = self.client.get(self.detail_url)

        self.assertEqual(
            response.context["current_campus_assignment"],
            placement,
        )

        self.assertContains(response, "This campus is inactive")

        placement.refresh_from_db()

        self.assertEqual(
            placement.status,
            StudentAssignCampus.AssignmentStatus.ACTIVE,
        )
        
    
    def test_campus_history_is_scoped_to_profile_owner(self):

        _, _, year, _ = self.create_academic_records()

        main_campus, second_campus = self.create_campuses()

        own_placement = self.create_placement(
            campus=main_campus,
            academic_year=year,
        )

        self.create_placement(
            student=self.other_student,
            campus=second_campus,
            academic_year=year,
            reason="Another student's placement",
        )

        self.client.force_login(self.student.user)

        response = self.client.get(self.detail_url)

        self.assertEqual(response.status_code, 200)

        self.assertEqual(
            list(response.context["campus_page"]),
            [own_placement],
        )

        self.assertNotContains(response, second_campus.name)


    def test_campus_history_empty_state(self):

        self.client.force_login(self.admin)

        response = self.client.get(self.detail_url)

        self.assertEqual(
            response.context["campus_page"].paginator.count,
            0,
        )

        self.assertContains(
            response,
            "No campus placement records",
        )
        
    
    def test_campus_and_enrollment_histories_paginate_independently(self):

        program, _, year, previous_year = (
            self.create_academic_records()
        )

        campus, _ = self.create_campuses()

        placement_ids = set()

        for index in range(11):

            self.create_enrollment(
                program=program,
                academic_year=year,
                is_primary=False,
                start_date=date(2026, 9, index + 1),
            )

            placement = self.create_placement(
                campus=campus,
                academic_year=previous_year,
                status=StudentAssignCampus.AssignmentStatus.ENDED,
                start_date=date(2025, 9, index + 1),
                end_date=date(2025, 9, index + 2),
            )

            placement_ids.add(placement.pk)

        self.client.force_login(self.admin)

        response = self.client.get(
            self.detail_url,
            {
                "enrollment_page": 2,
                "campus_page": 1,
            },
        )

        self.assertEqual(response.status_code, 200)

        enrollment_page = response.context["enrollment_page"]
        first_campus_page = response.context["campus_page"]

        self.assertEqual(enrollment_page.number, 2)
        self.assertEqual(first_campus_page.number, 1)
        self.assertEqual(len(first_campus_page), 10)

        # Following the campus pagination link must preserve
        # the selected enrollment history page.
        self.assertContains(
            response,
            "?enrollment_page=2&amp;campus_page=2#campus-history",
        )

        response = self.client.get(
            self.detail_url,
            {
                "enrollment_page": 2,
                "campus_page": 2,
            },
        )

        second_campus_page = response.context["campus_page"]

        self.assertEqual(
            response.context["enrollment_page"].number,
            2,
        )

        self.assertEqual(second_campus_page.number, 2)
        self.assertEqual(len(second_campus_page), 1)

        first_ids = {
            placement.pk for placement in first_campus_page
        }

        second_ids = {
            placement.pk for placement in second_campus_page
        }

        self.assertFalse(first_ids.intersection(second_ids))

        self.assertEqual(
            first_ids.union(second_ids),
            placement_ids,
        )

        # Enrollment pagination must also preserve the
        # currently selected campus history page.
        self.assertContains(
            response,
            "?enrollment_page=1&amp;campus_page=2#enrollment-history",
        )


    def test_invalid_campus_page_falls_back_to_first_page(self):

        self.client.force_login(self.admin)

        response = self.client.get(
            self.detail_url,
            {"campus_page": "invalid"},
        )

        self.assertEqual(response.status_code, 200)

        self.assertEqual(
            response.context["campus_page"].number,
            1,
        )
        
    
    def test_campus_history_loads_relationships_in_one_query(self):

        _, _, year, _ = self.create_academic_records()

        campus, _ = self.create_campuses()

        for index in range(3):

            self.create_placement(
                campus=campus,
                academic_year=year,
                status=StudentAssignCampus.AssignmentStatus.ENDED,
                start_date=date(2026, 9, index + 1),
                end_date=date(2026, 9, index + 2),
            )

        view = StudentDetailView()
        view.object = self.student

        with self.assertNumQueries(1):

            records = list(view.get_campus_records())

            for placement in records:

                _ = placement.campus.name
                _ = placement.campus.timezone
                _ = placement.academic_year.name

        self.assertEqual(len(records), 3)


    def test_arrival_formatter_handles_missing_and_invalid_timezones(self):

        campus, _ = self.create_campuses()

        timestamp = datetime(
            2026, 9, 3, 1, 15, 29,
            tzinfo=datetime_timezone.utc,
        )

        self.assertEqual(
            format_campus_arrival(None, campus),
            "Not recorded",
        )

        # Simulate malformed legacy configuration without
        # persisting an invalid timezone to the database.
        campus.timezone = "Invalid/Timezone"

        result = format_campus_arrival(timestamp, campus)

        self.assertIn("01:15:29", result)
        self.assertIn("UTC+0 fallback", result)

        naive_timestamp = timestamp.replace(tzinfo=None)

        result = format_campus_arrival(
            naive_timestamp,
            campus,
        )

        self.assertIn("Timezone unspecified", result)
        
 
    def test_unclaimed_account_requires_activation(self):
        """An administratively active account may still be unclaimed."""

        user = self.student.user
        user.is_claimed = False
        user.save(update_fields=["is_claimed"])

        self.client.force_login(self.admin)

        response = self.client.get(self.detail_url)

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Account activation required")
        self.assertContains(response, "Unclaimed")


    def test_locked_account_displays_sign_in_restriction(self):

        user = self.student.user

        user.accountStatus = User.AccountStatus.LOCKED
        user.is_active = False

        user.save(
            update_fields=["accountStatus", "is_active"],
        )

        self.client.force_login(self.admin)

        response = self.client.get(self.detail_url)

        self.assertContains(response, "Sign-in restricted")

        checks = {
            check["key"]: check["passed"]
            for check in response.context["profile_readiness"]["checks"]
        }

        self.assertFalse(checks["account"])


    def test_claimed_account_without_usable_password_is_identified(self):

        user = self.student.user

        user.is_claimed = True
        user.set_unusable_password()

        user.save(
            update_fields=["is_claimed", "password"],
        )

        self.client.force_login(self.admin)

        response = self.client.get(self.detail_url)

        self.assertContains(
            response,
            "Password configuration required",
        )


    def test_account_information_does_not_expose_credentials(self):

        user = self.student.user

        raw_password = "ProfileTestPassword123!"

        user.set_password(raw_password)
        user.save(update_fields=["password"])

        self.client.force_login(self.admin)

        response = self.client.get(self.detail_url)

        self.assertContains(
            response,
            "Account sign-in prerequisites are satisfied",
        )

        self.assertNotContains(response, raw_password)
        self.assertNotContains(response, user.password)


    def test_profile_readiness_identifies_missing_placements(self):
        """
        Missing institutional placements prevent basic housing
        readiness independently of academic enrollment.
        """
        self.client.force_login(self.admin)

        response = self.client.get(self.detail_url)

        self.assertEqual(response.status_code, 200)

        readiness = response.context["profile_readiness"]

        checks = {
            check["key"]: check["passed"]
            for check in readiness["checks"]
        }

        self.assertEqual(
            checks,
            {
                "account": True,
                "admission": True,
                "eligibility": True,
                "building": False,
                "campus": False,
            },
        )

        self.assertEqual(readiness["passed_count"], 3)
        self.assertEqual(readiness["total_count"], 5)
        self.assertEqual(readiness["percentage"], 60)
        self.assertFalse(readiness["all_satisfied"])

    def test_incomplete_profile_offers_authorized_placement_actions(self):
        """
        Administrators receive permitted placement actions.
        Students receive information without administrative access.
        """
        self.student.admission_status = (
            Student.AdmissionStatus.PENDING
        )

        self.student.eligibility_status = (
            Student.EligibilityStatus.PENDING
        )

        self.student.save(
            update_fields=[
                "admission_status",
                "eligibility_status",
            ],
        )

        campus_url = reverse(
            "profiles:student-campus-assignment-create",
            args=[self.student.pk],
        )

        building_url = reverse(
            "profiles:student-building-placements",
            args=[self.student.pk],
        )

        self.client.force_login(self.admin)

        response = self.client.get(self.detail_url)

        checks = {
            check["key"]: check
            for check in response.context[
                "profile_readiness"
            ]["checks"]
        }

        self.assertEqual(
            checks["admission"]["review_url"],
            "#admission-management",
        )

        self.assertEqual(
            checks["eligibility"]["review_url"],
            "#eligibility-management",
        )

        self.assertEqual(
            checks["campus"]["review_url"],
            campus_url,
        )

        # Campus placement must be established before readiness
        # offers a direct building authorization action.
        self.assertEqual(
            checks["building"]["review_url"],
            "#campus-information",
        )

        self.assertNotIn("enrollment", checks)

        self.assertEqual(
            self.client.get(campus_url).status_code,
            200,
        )

        self.client.force_login(self.student.user)

        response = self.client.get(self.detail_url)

        student_checks = {
            check["key"]: check
            for check in response.context[
                "profile_readiness"
            ]["checks"]
        }

        self.assertEqual(
            student_checks["campus"]["review_url"],
            "#campus-information",
        )

        self.assertEqual(
            student_checks["building"]["review_url"],
            "#campus-information",
        )

        self.assertContains(
            response,
            "Contact your housing administrator for help.",
        )

        for url in (campus_url, building_url):
            with self.subTest(url=url):
                self.assertNotContains(
                    response,
                    f'href="{url}"',
                )

                self.assertEqual(
                    self.client.get(url).status_code,
                    403,
                )

    def test_current_enrollment_link_opens_for_admin_and_owner_only(self):
        program, _, year, _ = self.create_academic_records()
        enrollment = self.create_enrollment(program=program, academic_year=year)
        enrollment_url = reverse("profiles:enrollment-detail", args=[enrollment.pk])

        for actor in (self.admin, self.student.user):
            with self.subTest(account_type=actor.account_type):
                self.client.force_login(actor)
                response = self.client.get(self.detail_url)
                self.assertContains(response, 'aria-label="View current enrollment"')
                self.assertContains(response, f'href="{enrollment_url}"')
                detail = self.client.get(enrollment_url)
                self.assertContains(detail, f'href="{self.detail_url}#enrollment-history"')

        self.client.force_login(self.other_student.user)
        self.assertEqual(self.client.get(enrollment_url).status_code, 404)

        self.client.force_login(self.staff)
        self.assertEqual(self.client.get(enrollment_url).status_code, 403)


    def test_profile_readiness_satisfies_all_current_record_checks(self):
        """
        Housing readiness requires effective institutional placement,
        but does not require an academic enrollment.
        """
        _, _, year, _ = self.create_academic_records()

        placement = self.create_authorized_building_placement(
            academic_year=year,
        )

        self.client.force_login(self.admin)

        response = self.client.get(self.detail_url)

        self.assertEqual(response.status_code, 200)

        readiness = response.context["profile_readiness"]

        self.assertEqual(readiness["passed_count"], 5)
        self.assertEqual(readiness["total_count"], 5)
        self.assertEqual(readiness["percentage"], 100)
        self.assertTrue(readiness["all_satisfied"])

        self.assertEqual(
            response.context["current_building_placement"],
            placement,
        )

        # Academic enrollment is not a housing prerequisite.
        self.assertFalse(self.student.enrollments.exists())

        self.assertContains(
            response,
            placement.building.name,
        )

        self.assertContains(response, "Checks satisfied")

        # Readiness does not replace authoritative validation
        # when an actual accommodation operation is attempted.
        self.assertContains(
            response,
            "They do not authorize accommodation",
        )


    def test_profile_readiness_keeps_admission_and_eligibility_independent(self):

        self.student.admission_status = (
            Student.AdmissionStatus.PENDING
        )

        self.student.eligibility_status = (
            Student.EligibilityStatus.ELIGIBLE
        )

        self.student.save(
            update_fields=[
                "admission_status",
                "eligibility_status",
                "updated_at",
            ],
        )

        self.client.force_login(self.admin)

        response = self.client.get(self.detail_url)

        checks = {
            check["key"]: check["passed"]
            for check in response.context["profile_readiness"]["checks"]
        }

        self.assertFalse(checks["admission"])
        self.assertTrue(checks["eligibility"])


    def test_profile_readiness_does_not_execute_additional_queries(self):
        """
        Readiness calculation must reuse the institutional records
        loaded by the profile view.
        """
        student = Student.objects.with_user().get(
            pk=self.student.pk,
        )

        current_campus_assignment = (
            student.current_campus_assignment
        )

        current_building_placement = (
            student.current_building_placement
        )

        view = StudentDetailView()
        view.object = student

        with self.assertNumQueries(0):
            readiness = view.get_profile_readiness(
                current_campus_assignment=(
                    current_campus_assignment
                ),
                current_building_placement=(
                    current_building_placement
                ),
            )

        self.assertEqual(readiness["passed_count"], 3)

    def test_unclaimed_account_does_not_change_profile_readiness(self):
        """
        Account claiming is required for student authentication,
        but is not a universal administrative allocation requirement.
        """
        _, _, year, _ = self.create_academic_records()

        self.create_authorized_building_placement(
            academic_year=year,
        )

        user = self.student.user
        user.is_claimed = False

        user.save(update_fields=["is_claimed"])

        self.client.force_login(self.admin)

        response = self.client.get(self.detail_url)

        self.assertEqual(response.status_code, 200)

        readiness = response.context["profile_readiness"]

        self.assertTrue(readiness["all_satisfied"])
        self.assertEqual(readiness["passed_count"], 5)

        self.assertContains(
            response,
            "Account activation required",
        )

        self.assertContains(
            response,
            "They do not authorize accommodation",
        )

    def test_continuous_records_from_previous_year_satisfy_readiness(self):
        """
        Effective institutional relationships remain valid even when
        their original academic year is no longer current.
        """
        program, _, _, previous_year = (
            self.create_academic_records()
        )

        enrollment = self.create_enrollment(
            program=program,
            academic_year=previous_year,
            year_of_study=3,
        )

        placement = self.create_authorized_building_placement(
            academic_year=previous_year,
        )

        self.client.force_login(self.admin)

        response = self.client.get(self.detail_url)

        self.assertEqual(response.status_code, 200)

        readiness = response.context["profile_readiness"]

        checks = {
            check["key"]: check["passed"]
            for check in readiness["checks"]
        }

        self.assertTrue(checks["campus"])
        self.assertTrue(checks["building"])
        self.assertNotIn("enrollment", checks)
        self.assertTrue(readiness["all_satisfied"])

        self.assertEqual(
            response.context["current_enrollment"],
            enrollment,
        )

        self.assertEqual(
            response.context["current_building_placement"],
            placement,
        )

        self.assertEqual(
            response.context["enrollment_page"].paginator.count,
            1,
        )

        self.assertEqual(
            response.context["campus_page"].paginator.count,
            1,
        )

    # ---------------------------------------------------------
    # PROFILE EDITING AND SELF-SERVICE
    # ---------------------------------------------------------

    def get_update_url(self, student=None) -> str:
        """Resolve the profile editing route for a student."""

        student = student or self.student

        return reverse(
            "profiles:student-update",
            args=[student.pk],
        )

    def profile_form_data(self, **overrides) -> dict:
        """Return valid self-service profile data."""

        return {
            "bio": "Updated profile biography.",
            **overrides,
        }

    def test_student_receives_restricted_profile_edit_form(self):

        self.client.force_login(self.student.user)

        response = self.client.get(
            self.get_update_url(),
        )

        self.assertEqual(response.status_code, 200)

        self.assertTemplateUsed(
            response,
            "profiles/students/edit.html",
        )

        self.assertEqual(
            set(response.context["form"].fields),
            {
                "bio",
            },
        )

        self.assertFalse(
            response.context["can_change_nationality"],
        )

        self.assertContains(
            response,
            self.student.nationality.name,
        )

        self.assertNotContains(
            response,
            'name="nationality"',
        )

    def test_admin_receives_nationality_edit_field(self):

        self.client.force_login(self.admin)

        response = self.client.get(
            self.get_update_url(),
        )

        self.assertEqual(response.status_code, 200)

        self.assertTrue(
            response.context["can_change_nationality"],
        )

        self.assertIn(
            "nationality",
            response.context["form"].fields,
        )

        self.assertContains(
            response,
            'name="nationality"',
        )

    def test_profile_contains_authorized_edit_action(self):

        for actor in (self.admin, self.student.user):

            with self.subTest(actor=actor.account_type):

                self.client.force_login(actor)

                response = self.client.get(self.detail_url)

                self.assertContains(
                    response,
                    f'href="{self.get_update_url()}"',
                )

                self.assertContains(response, "Edit profile")


    def test_student_can_submit_own_profile_update(self):

        self.client.force_login(self.student.user)

        response = self.client.post(
            self.get_update_url(),
            self.profile_form_data(),
            follow=True,
        )

        self.assertRedirects(
            response,
            self.detail_url,
        )

        self.student.refresh_from_db()

        self.assertEqual(
            self.student.bio,
            "Updated profile biography.",
        )

        self.assertEqual(
            self.student.nationality.code,
            "LR",
        )

        self.assertContains(
            response,
            "Student profile updated successfully.",
        )

    def test_student_cannot_submit_nationality_change(self):

        self.client.force_login(self.student.user)

        response = self.client.post(
            self.get_update_url(),
            self.profile_form_data(
                nationality="CN",
            ),
        )

        self.assertEqual(response.status_code, 200)

        self.assertContains(
            response,
            "Nationality can only be changed",
        )

        self.student.refresh_from_db()

        self.assertEqual(self.student.nationality.code, "LR")
        self.assertEqual(self.student.first_name, "Amara")

    def test_forged_institutional_fields_are_not_persisted(self):
        """Fields outside the form contract must not be updated."""

        original_user_id = self.student.user_id
        original_gender_id = self.student.gender_id
        original_student_id = self.student.student_id

        self.client.force_login(self.student.user)

        response = self.client.post(
            self.get_update_url(),
            self.profile_form_data(
                student_id="FORGED001",
                user=str(self.other_student.user_id),
                gender=999999,
                admission_status="WITHDRAWN",
                eligibility_status="SUSPENDED",
                accountStatus="LOCKED",
                date_of_birth="2000-01-01",
            ),
        )

        self.assertRedirects(
            response,
            self.detail_url,
        )

        self.student.refresh_from_db()
        self.student.user.refresh_from_db()

        self.assertEqual(
            self.student.student_id,
            original_student_id,
        )

        self.assertEqual(
            self.student.user_id,
            original_user_id,
        )

        self.assertEqual(
            self.student.gender_id,
            original_gender_id,
        )

        self.assertEqual(
            self.student.admission_status,
            Student.AdmissionStatus.ACCEPTED,
        )

        self.assertEqual(
            self.student.eligibility_status,
            Student.EligibilityStatus.ELIGIBLE,
        )

        self.assertEqual(
            self.student.user.accountStatus,
            User.AccountStatus.ACTIVE,
        )

        self.assertEqual(
            self.student.user.date_of_birth,
            date(2003, 4, 8),
        )

    def test_admin_can_update_student_nationality(self):

        self.client.force_login(self.admin)

        response = self.client.post(
            self.get_update_url(),
            self.profile_form_data(
                first_name="Amara", 
                middle_name="James", 
                last_name="Mensah",
                nationality="GH",
            ),
        )

        self.assertRedirects(
            response,
            self.detail_url,
        )

        self.student.refresh_from_db()

        self.assertEqual(
            self.student.nationality.code,
            "GH",
        )

    def test_invalid_profile_form_preserves_existing_information(self):

        self.client.force_login(self.student.user)

        response = self.client.post(
            self.get_update_url(),
            self.profile_form_data(
                bio="X" * 301,
            ),
        )

        self.assertEqual(response.status_code, 200)

        form = response.context["form"]

        self.assertIn("bio", form.errors)

        self.student.refresh_from_db()

        self.assertEqual(
            self.student.bio,
            "Interested in computer science and technology.",
        )

    def test_student_cannot_edit_another_students_profile(self):

        self.client.force_login(self.student.user)

        other_update_url = self.get_update_url(
            self.other_student,
        )

        response = self.client.get(other_update_url)

        self.assertEqual(response.status_code, 404)

        response = self.client.post(
            other_update_url,
            self.profile_form_data(
                first_name="Unauthorized",
            ),
        )

        self.assertEqual(response.status_code, 404)

        self.other_student.refresh_from_db()

        self.assertEqual(
            self.other_student.first_name,
            "Daniel",
        )

    def test_staff_cannot_edit_student_profile(self):

        self.client.force_login(self.staff)

        response = self.client.get(
            self.get_update_url(),
        )

        self.assertEqual(response.status_code, 403)

        response = self.client.post(
            self.get_update_url(),
            self.profile_form_data(),
        )

        self.assertEqual(response.status_code, 403)

    def test_profile_update_requires_csrf_token(self):

        client = Client(enforce_csrf_checks=True)
        client.force_login(self.student.user)

        response = client.post(
            self.get_update_url(),
            self.profile_form_data(
                first_name="Unauthorized",
            ),
        )

        self.assertEqual(response.status_code, 403)

        self.student.refresh_from_db()

        self.assertEqual(
            self.student.first_name,
            "Amara",
        )

    def test_forged_student_name_changes_are_rejected(self):

        self.client.force_login(self.student.user)

        original_name = self.student.full_name
        original_bio = self.student.bio

        for field_name in (
            "first_name",
            "middle_name",
            "last_name",
        ):
            with self.subTest(field=field_name):

                response = self.client.post(
                    self.get_update_url(),
                    self.profile_form_data(
                        **{field_name: "Unauthorized"},
                    ),
                )

                self.assertEqual(response.status_code, 200)
                self.assertTrue(
                    response.context["form"].non_field_errors()
                )

                self.student.refresh_from_db()

                self.assertEqual(
                    self.student.full_name,
                    original_name,
                )
                self.assertEqual(
                    self.student.bio,
                    original_bio,
                )

    def test_admin_can_submit_institutional_name_correction(self):

        self.client.force_login(self.admin)

        response = self.client.post(
            self.get_update_url(),
            self.profile_form_data(
                first_name="Amelia",
                middle_name="Grace",
                last_name="Johnson",
                nationality="LR",
            ),
        )

        self.assertRedirects(response, self.detail_url)

        self.student.refresh_from_db()

        self.assertEqual(
            self.student.full_name,
            "Amelia Grace Johnson",
        )


    # ---------------------------------------------------------
    # ADMISSION MANAGEMENT
    # ---------------------------------------------------------

    def admission_confirmation_url(self, action: str) -> str:

        return reverse(
            "profiles:student-admission-confirm",
            args=[self.student.pk, action],
        )

    def admission_operation_url(self, action: str) -> str:

        return reverse(
            f"profiles:student-{action}",
            args=[self.student.pk],
        )

    def test_admission_panel_displays_only_valid_actions(self):

        self.client.force_login(self.admin)

        status = Student.AdmissionStatus

        cases = {
            status.PENDING: {"accept", "reject", "withdraw"},
            status.ACCEPTED: {"withdraw"},
            status.REJECTED: set(),
            status.WITHDRAWN: set(),
        }

        for current_status, expected in cases.items():

            with self.subTest(status=current_status):

                Student.objects.filter(
                    pk=self.student.pk,
                ).update(
                    admission_status=current_status,
                )

                response = self.client.get(self.detail_url)

                self.assertEqual(response.status_code, 200)

                actual = {
                    action["key"]
                    for action in response.context["admission_actions"]
                }

                self.assertEqual(actual, expected)

                for action in expected:

                    self.assertContains(
                        response,
                        self.admission_confirmation_url(action),
                    )

    def test_student_does_not_receive_admission_controls(self):

        self.client.force_login(self.student.user)

        response = self.client.get(self.detail_url)

        self.assertEqual(
            response.context["admission_actions"],
            [],
        )

        self.assertNotContains(
            response,
            'id="admission-management"',
        )

    def test_admission_confirmation_get_does_not_modify_student(self):

        self.client.force_login(self.admin)

        response = self.client.get(
            self.admission_confirmation_url("withdraw"),
        )

        self.assertEqual(response.status_code, 200)

        self.assertTemplateUsed(
            response,
            "profiles/students/admission_confirmation.html",
        )

        self.assertTrue(response.context["action_allowed"])

        self.student.refresh_from_db()

        self.assertEqual(
            self.student.admission_status,
            Student.AdmissionStatus.ACCEPTED,
        )

    def test_invalid_admission_action_has_blocked_confirmation(self):

        self.client.force_login(self.admin)

        response = self.client.get(
            self.admission_confirmation_url("reject"),
        )

        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.context["action_allowed"])

        self.assertContains(
            response,
            "This operation is no longer available",
        )

    def test_unknown_admission_confirmation_action_returns_404(self):

        self.client.force_login(self.admin)

        response = self.client.get(
            self.admission_confirmation_url("unknown"),
        )

        self.assertEqual(response.status_code, 404)

    def test_admission_endpoints_require_administrative_permission(self):

        for actor in (self.student.user, self.staff):

            self.client.force_login(actor)

            for action in ("accept", "reject", "withdraw"):

                with self.subTest(
                    role=actor.account_type,
                    action=action,
                ):

                    response = self.client.get(
                        self.admission_confirmation_url(action),
                    )

                    self.assertEqual(response.status_code, 403)

                    response = self.client.post(
                        self.admission_operation_url(action),
                    )

                    self.assertEqual(response.status_code, 403)

        self.student.refresh_from_db()

        self.assertEqual(
            self.student.admission_status,
            Student.AdmissionStatus.ACCEPTED,
        )

    def test_admin_can_submit_pending_admission_decisions(self):

        self.client.force_login(self.admin)

        status = Student.AdmissionStatus

        cases = {
            "accept": status.ACCEPTED,
            "reject": status.REJECTED,
            "withdraw": status.WITHDRAWN,
        }

        for action, expected in cases.items():

            with self.subTest(action=action):

                Student.objects.filter(
                    pk=self.student.pk,
                ).update(
                    admission_status=status.PENDING,
                )

                response = self.client.post(
                    self.admission_operation_url(action),
                )

                self.assertRedirects(response, self.detail_url)

                self.student.refresh_from_db()

                self.assertEqual(
                    self.student.admission_status,
                    expected,
                )

                self.assertEqual(
                    self.student.eligibility_status,
                    Student.EligibilityStatus.ELIGIBLE,
                )

    def test_admission_operation_requires_csrf_protection(self):

        client = Client(enforce_csrf_checks=True)
        client.force_login(self.admin)

        response = client.post(
            self.admission_operation_url("withdraw"),
        )

        self.assertEqual(response.status_code, 403)

        self.student.refresh_from_db()

        self.assertEqual(
            self.student.admission_status,
            Student.AdmissionStatus.ACCEPTED,
        )

    def test_confirmation_cannot_execute_stale_admission_action(self):

        self.client.force_login(self.admin)

        Student.objects.filter(
            pk=self.student.pk,
        ).update(
            admission_status=Student.AdmissionStatus.PENDING,
        )

        response = self.client.get(
            self.admission_confirmation_url("accept"),
        )

        self.assertTrue(response.context["action_allowed"])

        # Another administrative decision occurs before submission.
        Student.objects.filter(
            pk=self.student.pk,
        ).update(
            admission_status=Student.AdmissionStatus.REJECTED,
        )

        response = self.client.post(
            self.admission_operation_url("accept"),
            follow=True,
        )

        self.assertRedirects(response, self.detail_url)

        self.assertContains(
            response,
            "Only a pending student can be accepted.",
        )

        self.student.refresh_from_db()

        self.assertEqual(
            self.student.admission_status,
            Student.AdmissionStatus.REJECTED,
        )


    # ---------------------------------------------------------
    # HOUSING ELIGIBILITY MANAGEMENT
    # ---------------------------------------------------------

    def eligibility_operation_url(self) -> str:

        return reverse(
            "profiles:student-eligibility",
            args=[self.student.pk],
        )

    def eligibility_redirect_url(self) -> str:

        return f"{self.detail_url}#eligibility-management"

    def test_admin_receives_eligibility_modal(self):

        self.client.force_login(self.admin)

        response = self.client.get(self.detail_url)

        self.assertEqual(response.status_code, 200)

        self.assertTrue(
            response.context["can_set_eligibility"],
        )

        self.assertTemplateUsed(
            response,
            "profiles/students/includes/eligibility_modal.html",
        )

        self.assertContains(
            response,
            'data-bs-target="#studentEligibilityModal"',
        )

        self.assertContains(
            response,
            'id="studentEligibilityModal"',
        )

        self.assertContains(
            response,
            'aria-label="Change housing eligibility"',
        )

        form = response.context["eligibility_form"]

        self.assertEqual(
            form.initial["eligibility_status"],
            self.student.eligibility_status,
        )

        self.assertEqual(
            form.initial["expected_eligibility_status"],
            self.student.eligibility_status,
        )

    def test_student_does_not_receive_eligibility_controls(self):

        self.client.force_login(self.student.user)

        response = self.client.get(self.detail_url)

        self.assertEqual(response.status_code, 200)

        self.assertFalse(
            response.context["can_set_eligibility"],
        )

        self.assertNotIn(
            "eligibility_form",
            response.context,
        )

        self.assertNotContains(
            response,
            'id="studentEligibilityModal"',
        )

    def test_eligibility_get_redirects_without_mutation(self):

        self.client.force_login(self.admin)

        response = self.client.get(
            self.eligibility_operation_url(),
        )

        self.assertRedirects(
            response,
            self.eligibility_redirect_url(),
            fetch_redirect_response=False,
        )

        self.student.refresh_from_db()

        self.assertEqual(
            self.student.eligibility_status,
            Student.EligibilityStatus.ELIGIBLE,
        )

    def test_admin_can_change_all_eligibility_statuses(self):

        self.client.force_login(self.admin)

        status = Student.EligibilityStatus

        for target in (
            status.PENDING,
            status.INELIGIBLE,
            status.SUSPENDED,
            status.ELIGIBLE,
        ):

            with self.subTest(target=target):

                self.student.refresh_from_db()

                response = self.client.post(
                    self.eligibility_operation_url(),
                    {
                        "eligibility_status": target,
                        "expected_eligibility_status": (
                            self.student.eligibility_status
                        ),
                    },
                    follow=True,
                )

                self.assertRedirects(
                    response,
                    self.eligibility_redirect_url(),
                )

                self.student.refresh_from_db()

                self.assertEqual(
                    self.student.eligibility_status,
                    target,
                )

                # Changing housing eligibility must not
                # change university admission or account status.
                self.assertEqual(
                    self.student.admission_status,
                    Student.AdmissionStatus.ACCEPTED,
                )

                self.student.user.refresh_from_db()

                self.assertEqual(
                    self.student.user.accountStatus,
                    User.AccountStatus.ACTIVE,
                )

                self.assertContains(
                    response,
                    "Housing eligibility saved:",
                )

    def test_invalid_eligibility_submission_preserves_status(self):

        self.client.force_login(self.admin)

        response = self.client.post(
            self.eligibility_operation_url(),
            {
                "eligibility_status": "INVALID",
                "expected_eligibility_status": "ELIGIBLE",
            },
            follow=True,
        )

        self.assertRedirects(
            response,
            self.eligibility_redirect_url(),
        )

        self.assertContains(
            response,
            "Select a valid choice",
        )

        self.student.refresh_from_db()

        self.assertEqual(
            self.student.eligibility_status,
            Student.EligibilityStatus.ELIGIBLE,
        )

    def test_stale_eligibility_submission_returns_current_status(self):

        self.client.force_login(self.admin)

        # Simulate another administrator changing eligibility
        # after the original profile page has been rendered.
        Student.objects.filter(
            pk=self.student.pk,
        ).update(
            eligibility_status=Student.EligibilityStatus.INELIGIBLE,
        )

        response = self.client.post(
            self.eligibility_operation_url(),
            {
                "eligibility_status": "SUSPENDED",
                "expected_eligibility_status": "ELIGIBLE",
            },
            follow=True,
        )

        self.assertRedirects(
            response,
            self.eligibility_redirect_url(),
        )

        self.assertContains(
            response,
            "Housing eligibility has changed",
        )

        self.student.refresh_from_db()

        self.assertEqual(
            self.student.eligibility_status,
            Student.EligibilityStatus.INELIGIBLE,
        )

        # The refreshed modal must reflect the current state.
        form = response.context["eligibility_form"]

        self.assertEqual(
            form.initial["expected_eligibility_status"],
            Student.EligibilityStatus.INELIGIBLE,
        )

    def test_eligibility_operation_requires_global_admin(self):

        for actor in (self.student.user, self.staff):

            with self.subTest(role=actor.account_type):

                self.client.force_login(actor)

                response = self.client.get(
                    self.eligibility_operation_url(),
                )

                self.assertEqual(response.status_code, 403)

                response = self.client.post(
                    self.eligibility_operation_url(),
                    {
                        "eligibility_status": "SUSPENDED",
                        "expected_eligibility_status": "ELIGIBLE",
                    },
                )

                self.assertEqual(response.status_code, 403)

        self.student.refresh_from_db()

        self.assertEqual(
            self.student.eligibility_status,
            Student.EligibilityStatus.ELIGIBLE,
        )

    def test_eligibility_operation_requires_csrf_token(self):

        client = Client(enforce_csrf_checks=True)
        client.force_login(self.admin)

        response = client.post(
            self.eligibility_operation_url(),
            {
                "eligibility_status": "SUSPENDED",
                "expected_eligibility_status": "ELIGIBLE",
            },
        )

        self.assertEqual(response.status_code, 403)

        self.student.refresh_from_db()

        self.assertEqual(
            self.student.eligibility_status,
            Student.EligibilityStatus.ELIGIBLE,
        )

    def test_eligibility_update_preserves_history_pagination(self):

        self.client.force_login(self.admin)

        query = "enrollment_page=2&campus_page=1"

        response = self.client.post(
            f"{self.eligibility_operation_url()}?{query}",
            {
                "eligibility_status": "INELIGIBLE",
                "expected_eligibility_status": "ELIGIBLE",
            },
        )

        expected_url = (
            f"{self.detail_url}?{query}#eligibility-management"
        )

        self.assertRedirects(
            response,
            expected_url,
            fetch_redirect_response=False,
        )


    # ---------------------------------------------------------
    # ACCOUNT MANAGEMENT MODALS
    # ---------------------------------------------------------

    def account_operation_url(self, action: str) -> str:
        return reverse(
            f"profiles:student-{action}",
            args=[self.student.pk],
        )

    def test_account_management_displays_valid_action_modals(self):

        self.client.force_login(self.admin)

        status = User.AccountStatus

        cases = {
            status.ACTIVE: {
                "deactivate-account",
                "suspend-account",
            },
            status.LOCKED: {
                "activate-account",
                "suspend-account",
            },
            status.SUSPENDED: {
                "restore-account",
            },
        }

        for source, expected_actions in cases.items():

            with self.subTest(status=source):

                User.objects.filter(
                    pk=self.student.user_id,
                ).update(
                    accountStatus=source,
                    is_active=source == status.ACTIVE,
                )

                response = self.client.get(self.detail_url)

                self.assertEqual(response.status_code, 200)

                actions = response.context["account_actions"]

                self.assertEqual(
                    {action["key"] for action in actions},
                    expected_actions,
                )

                for action in actions:

                    modal_id = action["modal_id"]

                    self.assertContains(
                        response,
                        f'id="{modal_id}"',
                        count=1,
                    )

                    self.assertContains(
                        response,
                        f'data-bs-target="#{modal_id}"',
                    )

                    self.assertContains(
                        response,
                        self.account_operation_url(action["key"]),
                    )

    def test_student_does_not_receive_account_management_controls(self):

        self.client.force_login(self.student.user)

        response = self.client.get(self.detail_url)

        self.assertEqual(response.status_code, 200)

        self.assertEqual(
            response.context["account_actions"],
            [],
        )

        self.assertNotContains(
            response,
            'id="account-management"',
        )

        self.assertTemplateNotUsed(
            response,
            "profiles/students/includes/account_status_modal.html",
        )

    def test_admin_can_execute_account_lifecycle_operations(self):

        self.client.force_login(self.admin)

        status = User.AccountStatus

        transitions = (
            ("deactivate-account", status.ACTIVE, status.LOCKED),
            ("activate-account", status.LOCKED, status.ACTIVE),
            ("suspend-account", status.ACTIVE, status.SUSPENDED),
            ("restore-account", status.SUSPENDED, status.ACTIVE),
        )

        for action, source, target in transitions:

            with self.subTest(action=action):

                response = self.client.post(
                    self.account_operation_url(action),
                    {"expected_account_status": source},
                )

                self.assertRedirects(
                    response,
                    f"{self.detail_url}#account-management",
                    fetch_redirect_response=False,
                )

                self.student.user.refresh_from_db()

                self.assertEqual(
                    self.student.user.accountStatus,
                    target,
                )

                self.assertEqual(
                    self.student.user.is_active,
                    target == status.ACTIVE,
                )

                self.student.refresh_from_db()

                self.assertEqual(
                    self.student.admission_status,
                    Student.AdmissionStatus.ACCEPTED,
                )

                self.assertEqual(
                    self.student.eligibility_status,
                    Student.EligibilityStatus.ELIGIBLE,
                )

    def test_invalid_or_stale_account_confirmation_is_rejected(self):

        self.client.force_login(self.admin)

        cases = (
            ({}, "This field is required"),
            (
                {"expected_account_status": "INVALID"},
                "Select a valid choice",
            ),
            (
                {"expected_account_status": "LOCKED"},
                "The account status has changed",
            ),
        )

        for data, expected_message in cases:

            with self.subTest(data=data):

                response = self.client.post(
                    self.account_operation_url("suspend-account"),
                    data,
                    follow=True,
                )

                self.assertContains(
                    response,
                    expected_message,
                )

                self.student.user.refresh_from_db()

                self.assertEqual(
                    self.student.user.accountStatus,
                    User.AccountStatus.ACTIVE,
                )

    def test_account_operations_require_admin_and_post(self):

        actions = (
            "activate-account",
            "deactivate-account",
            "suspend-account",
            "restore-account",
        )

        for actor in (self.student.user, self.staff):

            self.client.force_login(actor)

            for action in actions:

                with self.subTest(role=actor.account_type, action=action):

                    response = self.client.post(
                        self.account_operation_url(action),
                        {"expected_account_status": "ACTIVE"},
                    )

                    self.assertEqual(response.status_code, 403)

        self.client.force_login(self.admin)

        for action in actions:

            response = self.client.get(
                self.account_operation_url(action),
            )

            self.assertEqual(response.status_code, 405)

        self.student.user.refresh_from_db()

        self.assertEqual(
            self.student.user.accountStatus,
            User.AccountStatus.ACTIVE,
        )

    def test_account_modal_submission_enforces_csrf(self):

        client = Client(enforce_csrf_checks=True)
        client.force_login(self.admin)

        operation_url = self.account_operation_url(
            "deactivate-account",
        )

        data = {"expected_account_status": "ACTIVE"}

        # Requests without a token must not change the account.
        response = client.post(operation_url, data)

        self.assertEqual(response.status_code, 403)

        self.student.user.refresh_from_db()

        self.assertEqual(
            self.student.user.accountStatus,
            User.AccountStatus.ACTIVE,
        )

        # Verify that a legitimately rendered confirmation
        # form can successfully submit its CSRF token.
        response = client.get(self.detail_url)

        self.assertContains(
            response,
            'name="csrfmiddlewaretoken"',
        )

        data["csrfmiddlewaretoken"] = str(
            response.context["csrf_token"],
        )

        response = client.post(operation_url, data)

        self.assertRedirects(
            response,
            f"{self.detail_url}#account-management",
            fetch_redirect_response=False,
        )

        self.student.user.refresh_from_db()

        self.assertEqual(
            self.student.user.accountStatus,
            User.AccountStatus.LOCKED,
        )
    
    # ---------------------------------------------------------
    # PROTECTED STUDENT IDENTITY DELETION
    # ---------------------------------------------------------

    def create_unused_student(self) -> Student:
        """Create an unused identity eligible for protected deletion."""

        account = User.objects.create_student(
            date_of_birth=date(2004, 1, 1),
        )

        student = Student.objects.create(
            user=account,
            student_id="UNUSED001",
            first_name="Unused",
            last_name="Student",
            gender=self.gender,
            nationality="LR",
            admission_status=Student.AdmissionStatus.PENDING,
            eligibility_status=Student.EligibilityStatus.PENDING,
        )

        return StudentService.deactivate_account(
            actor=self.admin,
            student=student,
        )

    def student_delete_url(self, student: Student) -> str:
        return reverse(
            "profiles:student-delete",
            args=[student.pk],
        )

    def test_unused_student_identity_can_be_deleted(self):

        student = self.create_unused_student()

        student_pk = student.pk
        user_pk = student.user_id

        StudentService.delete_student(
            actor=self.admin,
            student=student,
            confirmation_student_id=student.student_id,
        )

        self.assertFalse(
            Student.objects.filter(pk=student_pk).exists()
        )

        self.assertFalse(
            User.objects.filter(pk=user_pk).exists()
        )

        self.assertTrue(
            User.objects.filter(pk=self.admin.pk).exists()
        )

    def test_student_deletion_rolls_back_if_account_deletion_fails(self):

        student = self.create_unused_student()

        student_pk = student.pk
        user_pk = student.user_id

        with patch.object(
            User,
            "delete",
            side_effect=IntegrityError("Simulated deletion failure"),
        ):
            with self.assertRaises(ConflictError):

                StudentService.delete_student(
                    actor=self.admin,
                    student=student,
                    confirmation_student_id=student.student_id,
                )

        # Neither identity should disappear when account deletion fails.
        self.assertTrue(
            Student.objects.filter(pk=student_pk).exists()
        )

        self.assertTrue(
            User.objects.filter(pk=user_pk).exists()
        )


    def test_academic_history_blocks_student_deletion(self):

        student = self.create_unused_student()
        program, _, year, _ = self.create_academic_records()

        enrollment = self.create_enrollment(
            student=student,
            program=program,
            academic_year=year,
            year_of_study=1,
        )

        with self.assertRaises(ConflictError):

            StudentService.delete_student(
                actor=self.admin,
                student=student,
                confirmation_student_id=student.student_id,
            )

        self.assertTrue(
            StudentEnrollment.objects.filter(
                pk=enrollment.pk,
            ).exists()
        )

        # Direct ORM deletion must also protect academic history.
        with self.assertRaises(ProtectedError):
            student.delete()

    def test_campus_history_blocks_student_deletion(self):

        student = self.create_unused_student()

        _, _, year, _ = self.create_academic_records()
        campus, _ = self.create_campuses()

        placement = self.create_placement(
            student=student,
            campus=campus,
            academic_year=year,
        )

        with self.assertRaises(ConflictError):

            StudentService.delete_student(
                actor=self.admin,
                student=student,
                confirmation_student_id=student.student_id,
            )

        self.assertTrue(
            StudentAssignCampus.objects.filter(
                pk=placement.pk,
            ).exists()
        )

        with self.assertRaises(ProtectedError):
            student.delete()

    def test_user_cannot_be_deleted_while_student_profile_exists(self):

        student = self.create_unused_student()

        with self.assertRaises(ProtectedError):
            student.user.delete()

        self.assertTrue(
            Student.objects.filter(pk=student.pk).exists()
        )

    def test_roommate_group_blocks_student_deletion(self):

        student = self.create_unused_student()

        group = RoommateGroup.objects.create(
            name="Protected roommate group",
            organizer=student,
        )

        with self.assertRaises(ConflictError):

            StudentService.delete_student(
                actor=self.admin,
                student=student,
                confirmation_student_id=student.student_id,
            )

        self.assertTrue(
            RoommateGroup.objects.filter(pk=group.pk).exists()
        )

    def test_administrative_audit_history_blocks_deletion(self):

        student = self.create_unused_student()

        LogEntry.objects.create(
            user=self.admin,
            content_type=ContentType.objects.get_for_model(Student),
            object_id=str(student.pk),
            object_repr=student.full_name,
            action_flag=ADDITION,
        )

        with self.assertRaises(ConflictError):

            StudentService.delete_student(
                actor=self.admin,
                student=student,
                confirmation_student_id=student.student_id,
            )

        self.assertTrue(
            Student.objects.filter(pk=student.pk).exists()
        )

    def test_previously_claimed_student_cannot_be_deleted(self):

        student = self.create_unused_student()

        User.objects.filter(pk=student.user_id).update(
            is_claimed=True,
        )

        with self.assertRaises(ConflictError):

            StudentService.delete_student(
                actor=self.admin,
                student=student,
                confirmation_student_id=student.student_id,
            )

        self.assertTrue(
            Student.objects.filter(pk=student.pk).exists()
        )

    def test_existing_admission_decision_blocks_deletion(self):

        student = self.create_unused_student()

        Student.objects.filter(pk=student.pk).update(
            admission_status=Student.AdmissionStatus.ACCEPTED,
        )

        with self.assertRaises(ConflictError):

            StudentService.delete_student(
                actor=self.admin,
                student=student,
                confirmation_student_id=student.student_id,
            )


    def test_admin_receives_deletion_confirmation_modal(self):

        student = self.create_unused_student()

        self.client.force_login(self.admin)

        response = self.client.get(
            reverse(
                "profiles:student-detail",
                args=[student.pk],
            ),
        )

        self.assertEqual(response.status_code, 200)

        self.assertTrue(
            response.context["can_delete_student"],
        )

        self.assertEqual(
            response.context["deletion_blockers"],
            [],
        )

        self.assertContains(
            response,
            'data-bs-target="#studentDeleteModal"',
        )

        self.assertContains(
            response,
            'id="studentDeleteModal"',
            count=1,
        )

        self.assertContains(
            response,
            'name="confirmation_student_id"',
        )

    def test_protected_identity_does_not_receive_delete_submit(self):

        self.client.force_login(self.admin)

        response = self.client.get(self.detail_url)

        self.assertTrue(
            response.context["deletion_blockers"],
        )

        self.assertNotContains(
            response,
            'name="confirmation_student_id"',
        )

    def test_student_does_not_receive_deletion_controls(self):

        self.client.force_login(self.student.user)

        response = self.client.get(self.detail_url)

        self.assertFalse(
            response.context["can_delete_student"],
        )

        self.assertNotContains(
            response,
            'id="studentDeleteModal"',
        )

    def test_student_deletion_requires_administrative_permission(self):

        student = self.create_unused_student()

        for actor in (self.student.user, self.staff):

            with self.subTest(role=actor.account_type):

                with self.assertRaises(PermissionDenied):

                    StudentService.delete_student(
                        actor=actor,
                        student=student,
                        confirmation_student_id=student.student_id,
                    )

                self.client.force_login(actor)

                response = self.client.post(
                    self.student_delete_url(student),
                    {
                        "confirmation_student_id": student.student_id,
                    },
                )

                self.assertEqual(response.status_code, 403)

        self.assertTrue(
            Student.objects.filter(pk=student.pk).exists()
        )


    def test_deletion_get_cannot_remove_identity(self):

        student = self.create_unused_student()

        self.client.force_login(self.admin)

        response = self.client.get(
            self.student_delete_url(student),
        )

        self.assertEqual(response.status_code, 405)

        self.assertTrue(
            Student.objects.filter(pk=student.pk).exists()
        )

    def test_wrong_confirmation_id_prevents_deletion(self):

        student = self.create_unused_student()

        self.client.force_login(self.admin)

        response = self.client.post(
            self.student_delete_url(student),
            {"confirmation_student_id": "WRONG-ID"},
            follow=True,
        )

        self.assertContains(
            response,
            "Enter the correct student ID",
        )

        self.assertTrue(
            Student.objects.filter(pk=student.pk).exists()
        )

    def test_stale_deletion_modal_cannot_delete_referenced_student(self):

        student = self.create_unused_student()

        self.client.force_login(self.admin)

        response = self.client.get(
            reverse(
                "profiles:student-detail",
                args=[student.pk],
            ),
        )

        self.assertEqual(
            response.context["deletion_blockers"],
            [],
        )

        # Simulate a new dependency appearing after the
        # administrator opened the confirmation interface.
        RoommateGroup.objects.create(
            name="New roommate group",
            organizer=student,
        )

        response = self.client.post(
            self.student_delete_url(student),
            {
                "confirmation_student_id": student.student_id,
            },
            follow=True,
        )

        self.assertContains(
            response,
            "The student has related records",
        )

        self.assertTrue(
            Student.objects.filter(pk=student.pk).exists()
        )

    def test_student_delete_requires_csrf_and_redirects_to_directory(self):

        student = self.create_unused_student()

        student_pk = student.pk
        user_pk = student.user_id

        client = Client(enforce_csrf_checks=True)
        client.force_login(self.admin)

        operation_url = self.student_delete_url(student)

        data = {
            "confirmation_student_id": student.student_id,
        }

        response = client.post(operation_url, data)

        self.assertEqual(response.status_code, 403)

        self.assertTrue(
            Student.objects.filter(pk=student_pk).exists()
        )

        response = client.get(
            reverse(
                "profiles:student-detail",
                args=[student_pk],
            ),
        )

        data["csrfmiddlewaretoken"] = str(
            response.context["csrf_token"],
        )

        response = client.post(operation_url, data)

        self.assertRedirects(
            response,
            reverse("profiles:student-list"),
        )

        self.assertFalse(
            Student.objects.filter(pk=student_pk).exists()
        )

        self.assertFalse(
            User.objects.filter(pk=user_pk).exists()
        )

    def create_authorized_building_placement(self, academic_year):
        """
        Create an effective campus and building relationship
        through the existing institutional placement workflow.

        This fixture does not create an enrollment, booking,
        reservation, or physical accommodation assignment.
        """
        building = make_hierarchy().building

        self.create_placement(
            campus=building.campus,
            academic_year=academic_year,
        )

        return BuildingPlacementService.authorize(
            actor=self.admin,
            student=self.student,
            building=building,
            start_date=academic_year.start_date,
            reason="Authorized student housing",
        )
