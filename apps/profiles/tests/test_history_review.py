from datetime import timedelta
from io import StringIO

from django.core.management import call_command, CommandError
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

    def test_unclassified_continuous_source_is_valid_signed_evidence(self):
        response = self.client.get(self.url, self.pair)
        self.assertRedirects(self.client.post(self.url, {
            **self.pair, "reason": "Verified annual duplicate", "review": response.context["review"],
        }), self.url)
        decision = AcademicHistoryReview.objects.get()
        original_evidence = decision.evidence
        original_year = self.source.academic_year_id
        call_command("migrate", "profiles", verbosity=0)
        try:
            StudentAssignCampus.objects.filter(pk=self.source.pk).update(academic_year=None)
            response = self.client.get(self.url, self.pair)
            self.assertContains(response, "Unclassified academic year")
            self.assertRedirects(self.client.post(self.url, {
                **self.pair, "reason": "Verified same source", "review": response.context["review"],
            }), self.url)
            decision.refresh_from_db()
            self.assertEqual(decision.evidence, original_evidence)
            self.assertEqual(AcademicHistoryReview.objects.count(), 1)
        finally:
            StudentAssignCampus.objects.filter(pk=self.source.pk).update(academic_year_id=original_year)
            call_command("migrate", "profiles", "0013", verbosity=0)

    def test_student_cannot_preview_or_apply(self):
        self.client.force_login(self.student.user)
        self.assertEqual(self.client.get(self.url, self.pair).status_code, 403)
        self.assertEqual(self.client.post(self.url, self.pair).status_code, 403)

    def test_confirmation_links_operational_history_reference(self):
        """
        A confirmed annual record must reference its review decision
        and must not compete with the continuous campus placement.
        """
        response = self.client.get(
            self.url,
            self.pair,
        )

        post = {
            **self.pair,
            "reason": "Verified continuous campus placement",
            "review": response.context["review"],
        }

        self.assertRedirects(
            self.client.post(self.url, post),
            self.url,
        )

        decision = AcademicHistoryReview.objects.get()

        self.source.refresh_from_db()
        self.annual.refresh_from_db()

        self.assertIsNone(
            self.source.history_decision_id,
        )

        self.assertEqual(
            self.annual.history_decision_id,
            decision.pk,
        )

        self.assertEqual(
            self.student.campus_assignments
            .covering_date(self.annual.start_date)
            .get(),
            self.source,
        )


    def test_repeat_confirmation_restores_missing_history_reference(self):
        """
        Reconfirming an existing decision restores a missing reference
        without duplicating the audit ledger or changing historical data.
        """
        response = self.client.get(
            self.url,
            self.pair,
        )

        post = {
            **self.pair,
            "reason": "Verified original institutional records",
            "review": response.context["review"],
        }

        self.assertRedirects(
            self.client.post(self.url, post),
            self.url,
        )

        decision = AcademicHistoryReview.objects.get()

        # Simulate a legacy review created before the direct history
        # reference was introduced. These tests run at migration 0013.
        StudentAssignCampus.objects.filter(
            pk=self.annual.pk,
        ).update(
            history_decision=None,
        )

        self.assertRedirects(
            self.client.post(self.url, post),
            self.url,
        )

        self.annual.refresh_from_db()

        self.assertEqual(
            AcademicHistoryReview.objects.count(),
            1,
        )

        self.assertEqual(
            self.annual.history_decision_id,
            decision.pk,
        )

        self.assertEqual(
            self.student.campus_assignments
            .covering_date(self.annual.start_date)
            .get(),
            self.source,
        )

    def test_migration_backfills_legacy_review_reference(self):
        """
        An existing administrator review must survive the migration
        even when its direct operational reference has not been set.
        """
        response = self.client.get(
            self.url,
            self.pair,
        )

        post = {
            **self.pair,
            "reason": "Verified continuous institutional placement",
            "review": response.context["review"],
        }

        self.assertRedirects(
            self.client.post(self.url, post),
            self.url,
        )

        decision = AcademicHistoryReview.objects.get()

        # Simulate a review recorded before direct operational
        # references were introduced.
        StudentAssignCampus.objects.filter(
            pk=self.annual.pk,
        ).update(
            history_decision=None,
        )

        # The preflight must not silently treat the missing
        # operational reference as already reconciled.
        with self.assertRaises(CommandError):
            call_command(
                "check_placement_history",
                stdout=StringIO(),
            )

        # Migration 0014 should safely recover the reference from
        # the existing authenticated administrator decision.
        try:
            call_command(
                "migrate",
                "profiles",
                "0014",
                verbosity=0,
            )

            self.annual.refresh_from_db()

            self.assertEqual(
                self.annual.history_decision_id,
                decision.pk,
            )

            self.assertEqual(
                AcademicHistoryReview.objects.count(),
                1,
            )

            self.assertEqual(
                self.student.campus_assignments
                .covering_date(self.annual.start_date)
                .get(),
                self.source,
            )

            call_command(
                "check_placement_history",
                stdout=StringIO(),
            )

        finally:
            call_command(
                "migrate",
                "profiles",
                "0013",
                verbosity=0,
            )

    def test_migration_rejects_conflicting_review_reference(self):
        """
        A historical reference attached to the wrong academic
        record must block migration rather than be overwritten.
        """
        response = self.client.get(
            self.url,
            self.pair,
        )

        post = {
            **self.pair,
            "reason": "Verified institutional evidence",
            "review": response.context["review"],
        }

        self.assertRedirects(
            self.client.post(self.url, post),
            self.url,
        )

        decision = AcademicHistoryReview.objects.get()

        # Deliberately create an invalid reference at migration
        # 0013 to verify that the upgrade detects corruption.
        StudentAssignCampus.objects.filter(
            pk=self.annual.pk,
        ).update(
            history_decision=None,
        )

        StudentAssignCampus.objects.filter(
            pk=self.source.pk,
        ).update(
            history_decision=decision,
        )

        try:
            with self.assertRaises(CommandError):
                call_command(
                    "check_placement_history",
                    stdout=StringIO(),
                )

            with self.assertRaisesRegex(
                RuntimeError,
                "inconsistent historical decision references",
            ):
                call_command(
                    "migrate",
                    "profiles",
                    "0014",
                    verbosity=0,
                )

            # The failed migration must not silently repair or
            # overwrite the inconsistent historical relationship.
            self.source.refresh_from_db()
            self.annual.refresh_from_db()

            self.assertEqual(
                self.source.history_decision_id,
                decision.pk,
            )

            self.assertIsNone(
                self.annual.history_decision_id,
            )

        finally:
            # Restore valid synthetic records so the test schema
            # can be upgraded during normal test cleanup.
            StudentAssignCampus.objects.filter(
                pk=self.source.pk,
            ).update(
                history_decision=None,
            )

            StudentAssignCampus.objects.filter(
                pk=self.annual.pk,
            ).update(
                history_decision=decision,
            )
