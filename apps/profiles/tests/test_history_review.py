from datetime import timedelta
from io import StringIO

from django.core.management import call_command
from django.test import TransactionTestCase
from django.urls import reverse

from apps.accounts.models import User
from apps.accommodations.tests import make_hierarchy
from apps.assignments.tests import make_student, make_year
from apps.profiles.models import AcademicHistoryReview, AcademicYear, StudentAssignCampus


class HistoryReviewTests(TransactionTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        call_command("migrate", "profiles", "0013", verbosity=0)

    @classmethod
    def tearDownClass(cls):
        try:
            call_command("migrate", "profiles", verbosity=0)
        finally:
            super().tearDownClass()

    def setUp(self):
        building = make_hierarchy().building
        year = make_year(building)
        self.student = make_student("REVIEW01", building.campus, year)
        self.source = self.student.campus_assignments.get()
        later = AcademicYear.objects.create(
            name="Later intake", start_date=year.end_date + timedelta(days=1),
            end_date=year.end_date + timedelta(days=366),
        )
        self.annual = StudentAssignCampus.objects.create(
            student=self.student, campus=building.campus, academic_year=later, start_date=later.start_date,
        )
        self.admin = User.objects.create_superuser(email="review@example.test", password="OnlyTestFixtures!")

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
        after = list(self.student.campus_assignments.order_by("pk").values())
        for old, new in zip(before, after, strict=True):
            old.pop("history_decision_id")
            new.pop("history_decision_id")
            self.assertEqual(old, new)
        call_command("migrate", "profiles", "0014", verbosity=0)
        self.assertEqual(self.student.campus_assignments.covering_date(self.annual.start_date).get(), self.source)
        call_command("migrate", "profiles", "0013", verbosity=0)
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
