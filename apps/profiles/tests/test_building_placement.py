from datetime import timedelta
from io import StringIO

from django.core.management import call_command, CommandError
from django.test import TestCase, TransactionTestCase

from apps.accounts.models import User
from apps.accommodations.tests import make_hierarchy
from apps.assignments.tests import make_staff, make_student, make_year
from apps.core.exceptions import ConflictError, PermissionDenied, ValidationError
from apps.profiles.models import AcademicYear, Staff, StudentAssignCampus, StudentBuildingPlacement
from apps.profiles.student.services.building_placement_service import BuildingPlacementService


class BuildingPlacementTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.building = make_hierarchy().building
        cls.year = make_year(cls.building)
        cls.student = make_student("PLACE01", cls.building.campus, cls.year)
        cls.admin = User.objects.create_superuser(email="placement@example.test", password="SyntheticFixture123!")

    def authorize(self, actor, **overrides):
        values = dict(student=self.student, building=self.building, start_date=self.year.end_date,
                      reason="Approved campus housing")
        return BuildingPlacementService.authorize(actor=actor, **(values | overrides))

    def test_continues_across_calendar_and_prevents_overlap(self):
        day = self.year.end_date + timedelta(days=2)
        placement = self.authorize(self.admin, start_date=day)
        self.assertEqual(placement.campus_placement, self.student.campus_assignments.get())
        self.assertEqual(placement.authorized_by, self.admin)
        with self.assertRaises(ConflictError):
            self.authorize(self.admin, start_date=day)
        self.assertEqual(StudentBuildingPlacement.objects.count(), 1)

    def test_only_global_administrators_authorize(self):
        for actor in (
            self.student.user,
            make_staff("STAFF01", self.building, Staff.Role.BUILDING_STAFF),
            make_staff("MANAGER01", self.building, Staff.Role.BUILDING_MANAGER),
        ):
            with self.subTest(actor=actor.pk), self.assertRaises(PermissionDenied):
                self.authorize(actor)
        self.assertFalse(StudentBuildingPlacement.objects.exists())

    def test_revalidates_operational_building(self):
        self.building.is_active = False
        self.building.save(update_fields=["is_active"])
        with self.assertRaises(ValidationError):
            self.authorize(self.admin)


class BuildingPlacementUpgradeTests(TransactionTestCase):
    def test_upgrade_preserves_ambiguous_campus_history(self):
        call_command("migrate", "profiles", "0008", verbosity=0)
        self.addCleanup(call_command, "migrate", "profiles", "0009", verbosity=0)
        building = make_hierarchy().building
        year = make_year(building)
        student = make_student("LEGACY01", building.campus, year)
        later = AcademicYear.objects.create(
            name="Next intake", start_date=year.end_date + timedelta(days=1),
            end_date=year.end_date + timedelta(days=366),
        )
        StudentAssignCampus.objects.create(
            student=student, campus=building.campus, academic_year=later,
            start_date=later.start_date, reason="Annual record",
        )
        history = StudentAssignCampus.objects.order_by("pk").values()
        before = list(history)
        call_command("migrate", "profiles", "0009", verbosity=0)
        with self.assertRaises(CommandError):
            call_command("check_placement_history", stdout=StringIO())
        self.assertEqual(list(history.all()), before)
        self.assertFalse(StudentBuildingPlacement.objects.exists())
