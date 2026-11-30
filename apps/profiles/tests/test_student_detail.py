
"""Integration tests for the read-only student profile workspace."""

from datetime import date

from django.test import TestCase
from django.urls import reverse

from apps.accounts.models import User
from apps.core.models.gender_model import Gender
from apps.profiles.student.models.student_models import Student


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
            "No current primary enrollment",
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
            "academic-information",
            "campus-information",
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
