from datetime import timedelta
from io import StringIO

from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse

from apps.accounts.models import User
from apps.accommodations.tests import make_hierarchy
from apps.assignments.tests import make_student, make_year
from apps.profiles.models import AcademicHistoryReview, AcademicYear, StudentAssignCampus


class HistoryReviewTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        building = make_hierarchy().building
        year = make_year(building)
        cls.student = make_student("REVIEW01", building.campus, year)
        cls.source = cls.student.campus_assignments.get()
        later = AcademicYear.objects.create(
            name="Later intake", start_date=year.end_date + timedelta(days=1),
            end_date=year.end_date + timedelta(days=366),
        )
        cls.annual = StudentAssignCampus.objects.create(
            student=cls.student, campus=building.campus, academic_year=later, start_date=later.start_date,
        )
        cls.admin = User.objects.create_superuser(email="review@example.test", password="OnlyTestFixtures!")

    def setUp(self):
        self.url = reverse("profiles:history-review")
        self.pair = {"kind": "campus", "primary_id": self.source.pk, "annual_id": self.annual.pk}
        self.client.force_login(self.admin)

    def test_preview_and_repeat_confirmation_preserve_original_rows(self):
        before = list(self.student.campus_assignments.order_by("pk").values())
        response = self.client.get(self.url, self.pair)
        post = {**self.pair, "reason": "Matched institutional record", "review": response.context["review"]}
        for _ in range(2):
            self.assertRedirects(self.client.post(self.url, post), self.url)
        self.assertEqual(AcademicHistoryReview.objects.count(), 1)
        self.assertEqual(before, list(self.student.campus_assignments.order_by("pk").values()))
        call_command("check_placement_history", stdout=StringIO())

    def test_changed_evidence_requires_new_preview(self):
        response = self.client.get(self.url, self.pair)
        StudentAssignCampus.objects.filter(pk=self.annual.pk).update(reason="Corrected evidence")
        post = {**self.pair, "reason": "Verified", "review": response.context["review"]}
        self.assertContains(self.client.post(self.url, post), "changed after review")
        self.assertFalse(AcademicHistoryReview.objects.exists())

    def test_student_cannot_preview_or_apply(self):
        self.client.force_login(self.student.user)
        self.assertEqual(self.client.get(self.url, self.pair).status_code, 403)
        self.assertEqual(self.client.post(self.url, self.pair).status_code, 403)
