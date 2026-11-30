
"""Integration and query-performance tests for the student directory."""

from datetime import date

from django.test import TestCase
from django.urls import reverse
from unittest.mock import patch

from apps.accounts.models import User
from apps.accommodations.models import Campus
from apps.core.models.gender_model import Gender
from apps.profiles.student.models.academic_year import AcademicYear
from apps.profiles.student.models.campus_assignment import StudentAssignCampus
from apps.profiles.student.models.enrollment import StudentEnrollment
from apps.profiles.student.models.program import Program
from apps.profiles.student.models.student_models import Student
from apps.university.models import University
from apps.profiles.views.student.student_views import StudentListView


class StudentDirectoryTests(TestCase):
    """Verify student discovery, filtering and profile access."""

    @classmethod
    def setUpTestData(cls):

        cls.admin = User.objects.create_superuser(
            email="directory-admin@example.com",
            password="DirectoryTestPassword123!",
        )

        cls.staff = User.objects.create_staff(
            date_of_birth=date(1990, 1, 1),
        )

        cls.staff.is_claimed = True
        cls.staff.save(update_fields=["is_claimed"])

        cls.gender, _ = Gender.objects.get_or_create(
            code="M",
            defaults={"name": "Male"},
        )

        cls.university = University.objects.create(
            code="UNI",
            name="Test University",
        )

        cls.campus = Campus.objects.create(
            university=cls.university,
            code="MAIN",
            name="Main Campus",
            address="University Road",
            city="Taiyuan",
            province="Shanxi",
            country="CN",
            timezone="Asia/Shanghai",
        )

        cls.year = AcademicYear.objects.create(
            name="2026/2027",
            start_date=date(2026, 9, 1),
            end_date=date(2027, 8, 31),
            is_active=True,
            is_current=True,
        )

        cls.previous_year = AcademicYear.objects.create(
            name="2025/2026",
            start_date=date(2025, 9, 1),
            end_date=date(2026, 8, 31),
            is_current=False,
            is_active=False,
        )

        cls.program = Program.objects.create(
            code="LANG-ZH",
            name="Chinese Language",
            program_type=Program.ProgramType.LANGUAGE,
            instruction_language=Program.InstructionLanguage.CHINESE,
        )

        cls.student = cls.create_student(
            student_id="2026000001",
            first_name="Amara",
            middle_name="James",
            last_name="Mensah",
            admission_status=Student.AdmissionStatus.ACCEPTED,
            eligibility_status=Student.EligibilityStatus.ELIGIBLE,
            is_claimed=True,
            email="amara@example.com",
        )

        cls.other_student = cls.create_student(
            student_id="2026000002",
            first_name="Daniel",
            last_name="Kamara",
            admission_status=Student.AdmissionStatus.PENDING,
            eligibility_status=Student.EligibilityStatus.PENDING,
            account_status=User.AccountStatus.LOCKED,
            is_claimed=False,
        )

        # Only the first student has academic records belonging
        # to the current academic year.
        StudentEnrollment.objects.create(
            student=cls.student,
            program=cls.program,
            academic_year=cls.year,
            start_date=date(2026, 9, 1),
            enrollment_status=StudentEnrollment.EnrollmentStatus.ACTIVE,
            is_primary=True,
        )

        StudentAssignCampus.objects.create(
            student=cls.student,
            campus=cls.campus,
            academic_year=cls.year,
            start_date=date(2026, 9, 1),
        )

        # Active records from previous academic years must not
        # appear as current information in the directory.
        StudentEnrollment.objects.create(
            student=cls.other_student,
            program=cls.program,
            academic_year=cls.previous_year,
            start_date=date(2025, 9, 1),
            enrollment_status=StudentEnrollment.EnrollmentStatus.ACTIVE,
            is_primary=True,
        )

        StudentAssignCampus.objects.create(
            student=cls.other_student,
            campus=cls.campus,
            academic_year=cls.previous_year,
            start_date=date(2025, 9, 1),
        )

    @classmethod
    def create_student(
        cls,
        *,
        student_id,
        first_name,
        last_name,
        middle_name="",
        email=None,
        admission_status=Student.AdmissionStatus.PENDING,
        eligibility_status=Student.EligibilityStatus.PENDING,
        account_status=User.AccountStatus.ACTIVE,
        is_claimed=False,
    ) -> Student:
        """Create a complete institutional student identity."""

        user = User.objects.create_student(
            date_of_birth=date(2003, 4, 8),
        )

        user.email = email
        user.is_claimed = is_claimed
        user.accountStatus = account_status
        user.is_active = account_status == User.AccountStatus.ACTIVE

        user.save(
            update_fields=[
                "email",
                "is_claimed",
                "accountStatus",
                "is_active",
            ],
        )

        return Student.objects.create(
            user=user,
            student_id=student_id,
            first_name=first_name,
            middle_name=middle_name,
            last_name=last_name,
            gender=cls.gender,
            nationality="LR",
            admission_status=admission_status,
            eligibility_status=eligibility_status,
        )

    def setUp(self):
        self.list_url = reverse("profiles:student-list")

    def assert_matching_students(self, filters, expected_students):
        """Check result membership independently of HTML presentation."""

        response = self.client.get(self.list_url, filters)

        self.assertEqual(response.status_code, 200)

        self.assertCountEqual(
            [student.pk for student in response.context["students"]],
            [student.pk for student in expected_students],
        )

        return response

    # ---------------------------------------------------------
    # AUTHORIZATION
    # ---------------------------------------------------------

    def test_anonymous_directory_access_redirects_to_login(self):

        response = self.client.get(self.list_url)

        self.assertRedirects(
            response,
            f"{reverse('accounts:login')}?next={self.list_url}",
            fetch_redirect_response=False,
        )

    def test_student_and_staff_cannot_browse_directory(self):

        for account in (self.student.user, self.staff):

            with self.subTest(account=account.account_type):

                self.client.force_login(account)

                response = self.client.get(self.list_url)

                self.assertEqual(response.status_code, 403)

                self.client.logout()

    # ---------------------------------------------------------
    # DIRECTORY PRESENTATION
    # ---------------------------------------------------------

    def test_directory_uses_shared_workspace(self):

        self.client.force_login(self.admin)

        response = self.client.get(self.list_url)

        self.assertTemplateUsed(
            response,
            "layouts/workspace.html",
        )

        self.assertTemplateUsed(
            response,
            "profiles/students/list.html",
        )

        self.assertContains(response, self.student.full_name)
        self.assertContains(response, self.student.student_id)

        self.assertContains(
            response,
            reverse(
                "profiles:student-detail",
                args=[self.student.pk],
            ),
        )

    def test_directory_displays_current_academic_information(self):

        self.client.force_login(self.admin)

        response = self.assert_matching_students(
            {"q": self.student.student_id},
            [self.student],
        )

        self.assertContains(response, self.program.name)
        self.assertContains(response, self.campus.name)

    def test_historical_records_are_not_displayed_as_current(self):

        self.client.force_login(self.admin)

        response = self.assert_matching_students(
            {"q": self.other_student.student_id},
            [self.other_student],
        )

        self.assertContains(
            response,
            "No current enrollment",
        )

        self.assertContains(
            response,
            "No current campus placement",
        )

        self.assertNotContains(response, self.program.name)
        self.assertNotContains(response, self.campus.name)

    def test_summary_metrics_are_independent_of_filters(self):

        self.client.force_login(self.admin)

        response = self.client.get(
            self.list_url,
            {"q": self.student.student_id},
        )

        self.assertEqual(response.context["paginator"].count, 1)

        self.assertEqual(
            response.context["student_summary"],
            {
                "total": 2,
                "eligible": 1,
                "pending_eligibility": 1,
            },
        )

    # ---------------------------------------------------------
    # SEARCH AND FILTERS
    # ---------------------------------------------------------
    
    def test_search_matches_student_identity_fields(self):
        """Verify case-insensitive partial matching across identity fields."""

        self.client.force_login(self.admin)

        cases = (
            (self.student.student_id, [self.student]),
            ("amara", [self.student, self.other_student]),
            ("james", [self.student]),
            ("mensah", [self.student]),
            ("Amara Mensah", [self.student]),
            ("Amara James Mensah", [self.student]),
            ("amara@example.com", [self.student]),
            ("kamara", [self.other_student]),
            ("DANIEL", [self.other_student]),
        )

        for term, expected_students in cases:
            with self.subTest(term=term):
                self.assert_matching_students(
                    {"q": term},
                    expected_students,
                )
                
    def test_search_with_no_matches_displays_empty_state(self):

        self.client.force_login(self.admin)

        response = self.assert_matching_students(
            {"q": "UNKNOWN"},
            [],
        )

        self.assertContains(response, "No matching students")

    def test_independent_status_filters(self):

        self.client.force_login(self.admin)

        cases = (
            (
                {"admission_status": "ACCEPTED"},
                self.student,
            ),
            (
                {"eligibility_status": "ELIGIBLE"},
                self.student,
            ),
            (
                {"account_status": "LOCKED"},
                self.other_student,
            ),
            (
                {"claim_status": "unclaimed"},
                self.other_student,
            ),
        )

        for filters, expected_student in cases:
            with self.subTest(filters=filters):

                self.assert_matching_students(
                    filters,
                    [expected_student],
                )

    def test_filters_can_be_combined(self):

        self.client.force_login(self.admin)

        self.assert_matching_students(
            {
                "admission_status": "ACCEPTED",
                "eligibility_status": "ELIGIBLE",
                "account_status": "ACTIVE",
                "claim_status": "claimed",
            },
            [self.student],
        )

        self.assert_matching_students(
            {
                "admission_status": "ACCEPTED",
                "account_status": "LOCKED",
            },
            [],
        )

    def test_invalid_filter_does_not_return_unfiltered_results(self):

        self.client.force_login(self.admin)

        response = self.client.get(
            self.list_url,
            {"admission_status": "INVALID"},
        )

        self.assertEqual(response.status_code, 200)

        self.assertIn(
            "admission_status",
            response.context["filter_form"].errors,
        )

        self.assertEqual(
            response.context["paginator"].count,
            0,
        )

    # ---------------------------------------------------------
    # PAGINATION AND QUERY PERFORMANCE
    # ---------------------------------------------------------

    def test_directory_paginates_student_records(self):

        for index in range(24):

            self.create_student(
                student_id=f"EXTRA{index:03d}",
                first_name="Additional",
                last_name=f"Student {index:02d}",
            )

        self.client.force_login(self.admin)

        response = self.client.get(self.list_url)

        self.assertEqual(response.context["paginator"].count, 26)
        self.assertEqual(len(response.context["students"]), 25)

        response = self.client.get(
            self.list_url,
            {"page": 2},
        )

        self.assertEqual(len(response.context["students"]), 1)

    def test_directory_relationships_use_three_queries(self):
        """Detect regressions that introduce per-student database queries."""

        with self.assertNumQueries(3):

            students = list(
                Student.objects.with_directory_context()
                .order_by("pk")
            )

            # Rendering prefetched academic and account information
            # must not trigger additional database queries.
            for student in students:

                _ = student.user.email
                _ = student.gender.name

                for enrollment in student.directory_enrollments:
                    _ = enrollment.program.name
                    _ = enrollment.academic_year.name

                for placement in student.directory_campus_assignments:
                    _ = placement.campus.name
                    _ = placement.academic_year.name

        self.assertEqual(len(students), 2)

    # ---------------------------------------------------------
    # PROFILE NAVIGATION AND ACCESS
    # ---------------------------------------------------------

    def test_admin_can_open_profile_from_directory(self):

        self.client.force_login(self.admin)

        response = self.client.get(
            reverse(
                "profiles:student-detail",
                args=[self.student.pk],
            )
        )

        self.assertEqual(response.status_code, 200)

        self.assertTemplateUsed(
            response,
            "profiles/students/detail.html",
        )

        self.assertContains(response, self.student.full_name)

    def test_student_can_open_own_profile_only(self):

        self.client.force_login(self.student.user)

        own_url = reverse(
            "profiles:student-detail",
            args=[self.student.pk],
        )

        response = self.client.get(
            reverse("profiles:student-self"),
        )

        self.assertRedirects(response, own_url)

        response = self.client.get(
            reverse(
                "profiles:student-detail",
                args=[self.other_student.pk],
            )
        )

        self.assertEqual(response.status_code, 404)

    def test_staff_cannot_open_student_profile(self):

        self.client.force_login(self.staff)

        response = self.client.get(
            reverse(
                "profiles:student-detail",
                args=[self.student.pk],
            )
        )

        self.assertEqual(response.status_code, 403)

    def test_active_account_filter_preserves_administrative_status(self):
        """
        Authentication restrictions must not change how the
        administrative account status is classified.
        """

        user = self.student.user
        user.is_active = False
        user.save(update_fields=["is_active"])

        self.client.force_login(self.admin)

        response = self.assert_matching_students(
            {"account_status": User.AccountStatus.ACTIVE},
            [self.student],
        )

        self.assertContains(
            response,
            "Authentication disabled",
        )

        self.assertContains(
            response,
            """
            <span class="dms-status" data-tone="warning">
                Active
            </span>
            """,
            html=True,
        )

    def test_directory_pagination_preserves_search_and_filters(self):
        """Moving between pages must retain the active directory filters."""

        self.other_student.admission_status = (
            Student.AdmissionStatus.ACCEPTED
        )

        self.other_student.save(
            update_fields=["admission_status", "updated_at"],
        )

        self.client.force_login(self.admin)

        # Use a smaller page size to exercise pagination without
        # creating dozens of unnecessary student fixtures.
        with patch.object(StudentListView, "paginate_by", 1):

            response = self.client.get(
                self.list_url,
                {
                    "q": "amara",
                    "admission_status": "ACCEPTED",
                },
            )

            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.context["paginator"].count, 2)

            self.assertContains(
                response,
                "q=amara&amp;admission_status=ACCEPTED&amp;page=2",
            )

            first_student = response.context["students"][0]

            response = self.client.get(
                self.list_url,
                {
                    "q": "amara",
                    "admission_status": "ACCEPTED",
                    "page": 2,
                },
            )

            self.assertEqual(
                response.context["page_obj"].number,
                2,
            )

            second_student = response.context["students"][0]

            self.assertNotEqual(first_student.pk, second_student.pk)

            self.assertCountEqual(
                [first_student.pk, second_student.pk],
                [self.student.pk, self.other_student.pk],
            )
            
        