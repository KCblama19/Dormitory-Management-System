from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from threading import Barrier
from unittest.mock import patch
from urllib.parse import urlencode

from django.db import connection, connections
from django.test import TestCase, TransactionTestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import User
from apps.accommodations.models import Bed, BedConfiguration, Building, Campus, Floor, Room
from apps.accommodations.services.room_service import RoomService
from apps.accommodations.services.building_setup_service import BuildingSetupService
from apps.accommodations.services.campus_service import CampusService
from apps.bookings.models.booking_models import (
    BookingHold, BookingParticipant, BookingPeriod, BookingRequest,
)
from apps.core.models.audit import AuditRecord
from apps.core.exceptions import ConflictError, DomainError, PermissionDenied, ValidationError
from apps.core.models.gender_model import Gender
from apps.profiles.staff.models.staff_models import Staff
from apps.profiles.student.models.student_models import Student
from apps.university.models import University


def accommodation_url(name, record=None):
    return reverse(f"accommodation:{name}", args=[record.pk] if record else None)


def make_hierarchy():
    university = University.objects.create(name="Fictional University", code="FICTION")
    campus = Campus.objects.create(
        university=university, name="River Campus", code="RIVER", country="CN",
        timezone="Asia/Shanghai",
    )
    configuration = BedConfiguration.objects.create(name="Twin", bed_count=2)
    building = Building.objects.create(
        campus=campus, name="Birch Hall", code="BIRCH", building_number="11",
        student_population=Building.StudentPopulation.INTERNATIONAL,
        gender_policy=Building.GenderPolicy.MIXED,
        max_floors=4, default_bed_configuration=configuration,
    )
    return Floor.objects.create(building=building, floor_number=1, max_rooms_per_floor=3)


class HierarchyTests(TestCase):
    def test_contextual_detail_scoped_inventory_metrics_and_empty_workspace(self):
        self.client.force_login(self.admin)
        campus = self.building.campus
        other_university = University.objects.create(name="Other University", code="OTHER")
        other = Campus.objects.create(university=other_university, name=campus.name, code="EMPTY", country="CN")
        self.other_building.campus = other
        self.other_building.save(update_fields=["campus"])
        self.room.beds.filter(position=2).update(status=Bed.Status.RETIRED)
        for kind, record, expected in (
            ("campus", campus, [1, 1, 1, 1]),
            ("building", self.building, [1, 1, 1]),
            ("floor", self.floor, [1, 1]),
            ("room", self.room, [1, 0, 1, "0%"]),
        ):
            with self.subTest(kind=kind):
                response = self.client.get(accommodation_url(f"{kind}-detail", record), {"section": "unsupported"})
                self.assertContains(response, 'id="record-glance"')
                self.assertEqual(response.context["detail"]["section"], "inventory")
                self.assertEqual([value for _, value, _ in response.context["detail"]["metrics"]][:len(expected)], expected)
                self.assertEqual(response.context["children"]["page"].paginator.count, 2 if kind == "room" else 1)
        positions = self.client.get(accommodation_url("floor-detail", self.floor), {"section": "positions"})
        self.assertEqual(positions.context["children"]["page"].paginator.count, 2)
        self.assertTrue(positions.context["children"]["directory"].endswith(f"?floor={self.floor.pk}"))
        self.assertContains(positions, "Retired")
        self.assertContains(positions, self.room.full_code)
        self.other_building.campus = campus
        self.other_building.save(update_fields=["campus"])
        response = self.client.get(accommodation_url("campus-detail", other))
        self.assertContains(response, "No buildings yet")
        self.assertContains(response, f'{accommodation_url("building-create")}?campus={other.pk}')
        response = self.client.get(accommodation_url("bed-detail", self.bed))
        self.assertContains(response, 'id="record-glance"')
        self.assertNotContains(response, "dms-contextual-metrics")
        self.assertIn("X-Record-Drawer", response.headers["Vary"])

    def test_contextual_room_inheritance_condition_and_zero_denominator(self):
        self.client.force_login(self.admin)
        config = BedConfiguration.objects.create(name="Floor triple", bed_count=3)
        self.floor.bed_configuration_override = config
        self.floor.is_restricted = True
        self.floor.restriction_note = "Residence staff"
        self.floor.status = Floor.FloorStatus.MAINTENANCE
        self.floor.save()
        self.room.beds.update(status=Bed.Status.RETIRED)
        url = accommodation_url("room-detail", self.room)
        response = self.client.get(url, {"section": "settings"})
        metrics = {name: value for name, value, _ in response.context["detail"]["metrics"]}
        self.assertEqual(metrics, {"Physical beds": 0, "Occupied beds": 0, "Available beds": 0, "Occupancy rate": "—"})
        self.assertContains(response, "Floor triple")
        self.assertContains(response, "Floor override")
        self.assertContains(response, "Residence staff")
        self.assertContains(response, "Maintenance")
        self.assertNotContains(response, ">Active<")
        response = self.client.get(accommodation_url("floor-detail", self.floor))
        self.assertContains(response, "Restricted")
        self.assertIsNone(response.context["children"].get("create"))
        self.floor.status = Floor.FloorStatus.INACTIVE
        self.floor.save(update_fields=["status"])
        self.assertContains(self.client.get(accommodation_url("floor-detail", self.floor)), "Inactive")

    def test_contextual_related_scope_and_room_commitment_states(self):
        from apps.assignments.models import AllocationRequest, AllocationRequestMember, Assignment

        campus = self.building.campus
        other = Campus.objects.create(university=campus.university, name="Other Campus", code="OTHER", country="CN")
        self.other_building.campus = other
        self.other_building.name = self.building.name
        self.other_building.save(update_fields=["campus", "name"])
        local_request, foreign_request = (
            AllocationRequest.objects.create(building=building, request_type=AllocationRequest.RequestType.INDIVIDUAL,
                                             allocation_strategy=AllocationRequest.AllocationStrategy.MANUAL)
            for building in (self.building, self.other_building)
        )
        gender, _ = Gender.objects.get_or_create(code="M", defaults={"name": "Male"})
        now = timezone.now()
        for index, (bed, state, request) in enumerate((
            (self.bed, Assignment.Status.CHECKED_IN, local_request),
            (self.room.beds.get(position=2), Assignment.Status.RESERVED, local_request),
            (self.other_room.beds.get(position=1), Assignment.Status.RESERVED, foreign_request),
            (self.bed, Assignment.Status.CHECKED_OUT, local_request),
        )):
            student = Student.objects.create(
                student_id=f"D96-{index}", first_name=f"Resident{index}", last_name="Fixture",
                user=User.objects.create_student(date_of_birth=date(2000, 1, 1)), gender=gender, nationality="CN",
            )
            member = AllocationRequestMember.objects.create(allocation_request=request, student=student)
            Assignment.objects.create(
                student=student, bed=bed, allocation_member=member, status=state,
                expected_check_in=now.date(), check_in_deadline=now.date(),
                actual_check_in=now - timedelta(days=1) if state != Assignment.Status.RESERVED else None,
                actual_check_out=now if state == Assignment.Status.CHECKED_OUT else None,
            )
        self.client.force_login(self.admin)
        campus_url = accommodation_url("campus-detail", campus)
        allocations = self.client.get(campus_url, {"section": "allocations"})
        self.assertEqual(list(allocations.context["children"]["page"]), [local_request])
        assignments = self.client.get(campus_url, {"section": "assignments"})
        self.assertEqual(assignments.context["children"]["page"].paginator.count, 2)
        self.assertNotContains(assignments, "Resident2")
        room_url = accommodation_url("room-detail", self.room)
        response = self.client.get(room_url)
        self.assertContains(response, "50%")
        self.assertContains(response, "Occupied")
        self.assertContains(response, "Reserved")
        self.assertNotContains(response, "Resident0")
        self.assertNotContains(response, "Resident1")
        history = self.client.get(room_url, {"section": "history", "view": "table"})
        self.assertContains(history, "Resident3")
        self.assertNotContains(history, "Resident0")
        inventory_link = history.context["detail"]["sections"][0][-1]
        self.assertEqual(inventory_link, room_url)

        self.client.force_login(self.make_staff("D96-SCOPED"))
        self.assertEqual(self.client.get(campus_url, {"section": "allocations"}).status_code, 403)
        self.assertEqual(self.client.get(accommodation_url("room-detail", self.other_room),
                                         {"section": "assignments"}).status_code, 404)
        response = self.client.get(room_url)
        self.assertNotContains(response, "Resident0")
        self.assertNotContains(response, accommodation_url("room-set-bed-configuration", self.room))

    def test_contextual_floor_table_annotations_have_bounded_queries(self):
        self.client.force_login(self.admin)
        url = accommodation_url("building-detail", self.building)
        with CaptureQueriesContext(connection) as small:
            response = self.client.get(url)
        self.assertEqual(response.context["children"]["page"][0].physical_bed_count, 2)
        for number in (2, 3, 4):
            floor = Floor.objects.create(building=self.building, floor_number=number, max_rooms_per_floor=2)
            RoomService.create_room(actor=self.admin, floor=floor)
        with CaptureQueriesContext(connection) as larger:
            response = self.client.get(url)
        self.assertEqual(len(small), len(larger))
        self.assertEqual([floor.room_count for floor in response.context["children"]["page"]], [1, 1, 1, 1])



    def test_campus_grace_default_requires_global_admin_and_accepts_zero(self):
        campus = self.building.campus
        other = Campus.objects.create(
            university=campus.university, name="Second setting campus", code="SECOND",
            country=campus.country, city="Test City", timezone=campus.timezone,
            default_check_in_grace_period_days=2,
        )
        self.assertEqual(campus.default_check_in_grace_period_days, 0)
        staff = User.objects.create_staff(date_of_birth=date(1990, 1, 1))
        values = dict(
            campus=campus, name=campus.name, code=campus.code,
            address="Fictional campus road", city="Test City", country=campus.country,
        )
        with self.assertRaises(PermissionDenied):
            CampusService.update_campus(actor=staff, default_check_in_grace_period_days=4, **values)
        for invalid in (-1, 1.5, True):
            with self.subTest(invalid=invalid), self.assertRaises(ValidationError):
                CampusService.update_campus(actor=self.admin, default_check_in_grace_period_days=invalid, **values)
        for days in (4, 0):
            CampusService.update_campus(actor=self.admin, default_check_in_grace_period_days=days, **values)
            campus.refresh_from_db()
            self.assertEqual(campus.default_check_in_grace_period_days, days)
        other.refresh_from_db()
        self.assertEqual(other.default_check_in_grace_period_days, 2)

    @classmethod
    def setUpTestData(cls):
        cls.admin = User.objects.create_superuser(email="phase7-admin@example.test", password="TestFixturesOnly123!")
        cls.floor = make_hierarchy()
        cls.building = cls.floor.building
        cls.configuration = cls.building.default_bed_configuration
        cls.room = RoomService.create_room(actor=cls.admin, floor=cls.floor)
        cls.bed = cls.room.beds.get(position=1)
        cls.other_building = Building.objects.create(
            campus=cls.building.campus, name="Cedar Hall", code="CEDAR", building_number="12",
            student_population=cls.building.student_population,
            gender_policy=cls.building.gender_policy,
            max_floors=4, default_bed_configuration=cls.configuration,
        )
        cls.other_floor = Floor.objects.create(
            building=cls.other_building, floor_number=1, max_rooms_per_floor=3,
        )
        cls.other_room = RoomService.create_room(actor=cls.admin, floor=cls.other_floor)

    def make_staff(self, identifier, role=Staff.Role.BUILDING_STAFF, status=Staff.Status.ACTIVE):
        user = User.objects.create_staff(date_of_birth=date(1990, 1, 1))
        user.is_claimed = True
        user.save(update_fields=["is_claimed"])
        gender, _ = Gender.objects.get_or_create(code="M", defaults={"name": "Male"})
        Staff.objects.create(
            user=user, staff_id=identifier, first_name="Test", last_name="Worker",
            gender=gender, building=self.building, role=role, status=status,
        )
        return user

    def test_bed_directory_hierarchy_choices_and_results_stay_in_scope(self):
        self.client.force_login(self.admin)
        bed_list = accommodation_url("bed-list")
        response = self.client.get(bed_list, {
            "building": self.building.pk, "floor": self.floor.pk, "room": self.room.pk,
        })
        self.assertEqual(list(response.context["page_obj"]), list(self.room.beds.order_by("position")))
        self.assertQuerySetEqual(response.context["filters"].fields["floor"].queryset, [self.floor])
        self.assertQuerySetEqual(response.context["filters"].fields["room"].queryset, [self.room])

        response = self.client.get(bed_list, {"building": self.building.pk, "floor": self.other_floor.pk})
        self.assertIn("floor", response.context["filters"].errors)
        self.assertFalse(response.context["page_obj"])

        self.client.force_login(self.make_staff("D2-SCOPED"))
        response = self.client.get(bed_list, {"building": self.other_building.pk})
        self.assertNotIn("building", response.context["filters"].fields)
        self.assertQuerySetEqual(response.context["filters"].fields["floor"].queryset, [self.floor])
        self.assertEqual(list(response.context["page_obj"]), list(self.room.beds.order_by("position")))
        response = self.client.get(bed_list, {"room": self.other_room.pk})
        self.assertIn("room", response.context["filters"].errors)
        self.assertFalse(response.context["page_obj"])

    def post_and_follow(self, name, values, record=None, *, namespace="accommodation"):
        url = reverse(f"{namespace}:{name}", args=[record.pk] if record else None)
        response = self.client.post(url, values)
        self.assertEqual(response.status_code, 302, getattr(response, "context", None))
        self.assertEqual(self.client.get(response.url).status_code, 200)

    def test_admin_creates_hierarchy_from_university_through_generated_beds(self):
        self.client.force_login(self.admin)
        self.post_and_follow("university-create", {
            "name": "Phase Seven University", "code": "PSEVEN", "website": "",
        }, namespace="university")
        university = University.objects.get(code="PSEVEN")
        self.post_and_follow("campus-create", {
            "university": university.pk, "name": "Garden Campus", "code": "GARDEN",
            "address": "College Road", "postal_code": "", "city": "Taiyuan",
            "province": "Shanxi", "country": "CN", "timezone": "Asia/Shanghai",
        })
        campus = university.campuses.get()
        campus_detail = self.client.get(accommodation_url("campus-detail", campus))
        self.assertContains(campus_detail, reverse("accommodation:building-create", query={"campus": campus.pk}))
        self.assertContains(self.client.get(accommodation_url("campus-list"), {
            "university": university.pk, "status": "active", "q": "Garden",
        }), campus.name)
        self.assertNotContains(self.client.get(accommodation_url("campus-list"), {
            "university": university.pk,
        }), self.building.campus.name)
        self.post_and_follow("bed-configuration-create", {"name": "Triple", "bed_count": 3})
        configuration = BedConfiguration.objects.get(name="Triple")
        self.post_and_follow("building-create", {
            "campus": campus.pk, "name": "Maple Hall", "code": "MAPLE",
            "building_number": "13", "student_population": self.building.student_population,
            "gender_policy": self.building.gender_policy, "max_floors": 2,
            "default_bed_configuration": configuration.pk,
        })
        building = campus.buildings.get()
        building_detail = self.client.get(accommodation_url("building-detail", building))
        self.assertContains(building_detail, "Add another building")
        self.assertContains(building_detail, accommodation_url("building-setup", building))
        self.post_and_follow("floor-create", {"building": building.pk, "max_rooms_per_floor": 2})
        floor = building.floors.get()
        response = self.client.get(accommodation_url("room-create"), {"floor": floor.pk})
        self.assertEqual(response.context["form"].initial["floor"], floor.pk)
        self.post_and_follow("room-create", {"floor": floor.pk})
        room = floor.rooms.get()
        self.assertEqual(list(room.beds.values_list("position", flat=True)), [1, 2, 3])
        room_response = self.client.get(accommodation_url("room-detail", room))
        self.assertContains(room_response, "Commitment")
        self.assertContains(room_response, "Available")
        self.assertContains(self.client.get(accommodation_url("bed-detail", room.beds.first())), "Position")

    def test_scope_and_forged_write(self):
        manager = self.make_staff("TESTMGR", Staff.Role.BUILDING_MANAGER)
        self.client.force_login(manager)
        self.assertContains(self.client.get(accommodation_url("building-list")), "My building")
        self.assertNotContains(self.client.get(accommodation_url("building-list")), "Cedar Hall")
        self.assertNotContains(self.client.get(accommodation_url("room-list")), self.other_room.full_code)
        for name, record in (
            ("building-update", self.other_building),
            ("floor-remove-restriction", self.other_floor),
            ("room-set-bed-configuration", self.other_room),
            ("bed-set-maintenance", self.other_room.beds.first()),
        ):
            with self.subTest(name=name):
                url = accommodation_url(name, record)
                self.assertEqual(self.client.get(url).status_code, 404)
                self.assertEqual(self.client.post(url).status_code, 404)
        response = self.client.post(accommodation_url("room-create"), {"floor": self.other_floor.pk})
        self.assertTrue(response.context["form"].has_error("floor", "invalid_choice"))
        self.assertEqual(self.other_floor.rooms.count(), 1)
        self.post_and_follow("floor-update", {"max_rooms_per_floor": 4}, self.floor)
        self.assertEqual(Floor.objects.get(pk=self.floor.pk).max_rooms_per_floor, 4)

    def test_anonymous_and_ineligible_staff_and_students(self):
        url = accommodation_url("building-list")
        self.assertRedirects(self.client.get(url), f"{reverse('accounts:login')}?next={url}")
        accounts = (
            User.objects.create_student(date_of_birth=date(2000, 1, 1)),
            User.objects.create_staff(date_of_birth=date(1990, 1, 1)),
            self.make_staff("INACTIVE", status=Staff.Status.INACTIVE),
            self.make_staff("UNKNOWN", role="CAMPUS_STAFF"),
        )
        for account in accounts:
            account.is_claimed = True
            account.save(update_fields=["is_claimed"])
            self.client.force_login(account)
            self.assertEqual(self.client.get(url).status_code, 403)
            self.assertEqual(self.client.get(accommodation_url("bed-configuration-list")).status_code, 403)
            self.assertEqual(self.client.get(accommodation_url("floor-detail", self.floor)).status_code, 403)
            self.assertEqual(
                self.client.get(
                    accommodation_url("bed-update-position", self.bed),
                    {"dialog_origin": accommodation_url("bed-list")},
                    HTTP_X_WORKSPACE_DIALOG="1",
                ).status_code,
                403,
            )

    def test_staff_operational_permissions_and_floor_status_preservation(self):
        self.client.force_login(self.make_staff("OPERATOR"))
        for name, obj in (
            ("floor-create", None), ("floor-update", self.floor), ("floor-activate", self.floor),
            ("bed-update-position", self.bed), ("bed-configuration-update", self.configuration),
            ("bed-configuration-create", None), ("bed-configuration-activate", self.configuration),
            ("bed-configuration-deactivate", self.configuration),
        ):
            with self.subTest(name=name):
                url = accommodation_url(name, obj)
                self.assertEqual(self.client.get(url).status_code, 403)
                self.assertEqual(self.client.post(url).status_code, 403)

        self.post_and_follow("floor-set-restriction", {"restriction_note": "Repairs"}, self.floor)
        self.post_and_follow("floor-maintenance", {}, self.floor)
        self.post_and_follow("floor-remove-restriction", {}, self.floor)
        self.floor.refresh_from_db()
        self.assertFalse(self.floor.is_restricted)
        self.assertFalse(self.floor.restriction_note)
        self.assertEqual(self.floor.status, Floor.FloorStatus.MAINTENANCE)
        confirmation = self.client.get(accommodation_url("bed-set-maintenance", self.bed))
        self.assertContains(confirmation, "Confirm change")
        self.bed.refresh_from_db()
        self.assertEqual(self.bed.status, Bed.Status.AVAILABLE)
        self.post_and_follow("bed-set-maintenance", {}, self.bed)
        self.bed.refresh_from_db()
        self.assertEqual(self.bed.status, Bed.Status.MAINTENANCE)

    def test_catalog_protects_referenced_configurations(self):
        self.client.force_login(self.admin)
        for route, data in (
            ("bed-configuration-deactivate", {}),
            ("bed-configuration-update", {"name": "Twin", "bed_count": 1}),
        ):
            response = self.client.post(accommodation_url(route, self.configuration), data)
            self.assertTrue(response.context["form"].non_field_errors())
        self.configuration.refresh_from_db()
        self.assertTrue(self.configuration.is_active)
        self.assertEqual(self.configuration.bed_count, 2)

    def test_reconfiguration_reviews_and_preserves_retired_bed_records(self):
        self.client.force_login(self.make_staff("ROOMMGR", Staff.Role.BUILDING_MANAGER))
        target = BedConfiguration.objects.create(name="Single", bed_count=1)
        url = accommodation_url("room-set-bed-configuration", self.room)
        selection = {"target_configuration": target.pk}
        review = self.client.post(url, selection)
        excess_bed = self.room.beds.get(position=2)
        self.assertContains(review, excess_bed.code)
        self.assertEqual(Bed.objects.get(pk=excess_bed.pk).status, Bed.Status.AVAILABLE)
        confirmation = {**selection, "review": review.context["review"]}
        self.assertRedirects(self.client.post(url, confirmation), accommodation_url("room-detail", self.room))
        excess_bed.refresh_from_db()
        self.assertEqual(excess_bed.status, Bed.Status.RETIRED)
        for route in ("bed-set-maintenance", "bed-set-available", "bed-restore"):
            response = self.client.post(accommodation_url(route, excess_bed))
            self.assertTrue(response.context["form"].non_field_errors())
        stale = self.client.post(url, confirmation)
        self.assertContains(stale, "inventory changed")

        selection = {"target_configuration": self.configuration.pk}
        review = self.client.post(url, selection)
        self.assertRedirects(
            self.client.post(url, {**selection, "review": review.context["review"]}),
            accommodation_url("room-detail", self.room),
        )
        excess_bed.refresh_from_db()
        self.assertEqual(excess_bed.status, Bed.Status.AVAILABLE)

    def test_open_booking_hold_blocks_retirement_and_maintenance(self):
        self.client.force_login(self.admin)
        bed = self.room.beds.get(position=2)
        gender, _ = Gender.objects.get_or_create(code="M", defaults={"name": "Male"})
        student = Student.objects.create(
            user=User.objects.create_student(date_of_birth=date(2000, 1, 1)),
            student_id="TESTHOLD", first_name="Fictional", last_name="Student",
            gender=gender, nationality="CN",
        )
        now = timezone.now()
        period = BookingPeriod.objects.create(
            building=self.building, name="Test booking window",
            opens_at=now - timedelta(days=1), closes_at=now + timedelta(days=1),
        )
        booking = BookingRequest.objects.create(
            applicant=student, room=self.room, period=period,
            planned_check_in=now.date(), expires_at=now + timedelta(hours=1),
        )
        participant = BookingParticipant.objects.create(booking=booking, student=student)
        target = BedConfiguration.objects.create(name="Single", bed_count=1)
        room_url = accommodation_url("room-set-bed-configuration", self.room)
        selection = {"target_configuration": target.pk}
        review = self.client.post(room_url, selection)
        BookingHold.objects.create(participant=participant, bed=bed)

        campus = self.building.campus
        response = self.client.post(accommodation_url("campus-update", campus), {
            "name": campus.name, "code": campus.code, "country": "CN",
            "region_id": "other", "province": "Shanxi", "place_id": "other",
            "city": "Taiyuan", "address": "Test campus road", "timezone": "Etc/UTC",
        })
        self.assertIn("Resolve housing commitments", str(response.context["form"].non_field_errors()))
        campus.refresh_from_db()
        self.assertEqual(campus.timezone, "Asia/Shanghai")

        response = self.client.post(room_url, {**selection, "review": review.context["review"]})
        self.assertContains(response, "booking holds")
        response = self.client.post(accommodation_url("bed-set-maintenance", bed))
        self.assertContains(response, "open booking hold")
        response = self.client.post(accommodation_url("floor-maintenance", self.floor))
        self.assertContains(response, "booking holds")
        bed.refresh_from_db()
        self.assertEqual(bed.status, Bed.Status.AVAILABLE)
        self.assertNotContains(self.client.get(accommodation_url("bed-detail", bed)), student.full_name)
        inventory = self.client.get(accommodation_url("floor-detail", self.floor))
        held = inventory.context["children"]["page"][0].inventory_beds[1]
        self.assertTrue(held.held)
        self.assertEqual(held.state_label, "Held")
        self.assertContains(inventory, 'class="dms-bed-symbol"')
        self.assertContains(inventory, f'{bed.code} &middot; Held')
        self.assertContains(inventory, 'class="bi bi-hourglass dms-bed-state-icon"')
        room_response = self.client.get(accommodation_url("room-detail", self.room))
        self.assertContains(room_response, "Booking hold")
        self.assertEqual(dict((label, value) for label, value, _ in room_response.context["detail"]["metrics"])["Available beds"], 1)
        self.assertNotContains(room_response, student.full_name)
        self.assertNotContains(inventory, student.full_name)
        fragment = self.client.get(accommodation_url("bed-detail", bed), HTTP_X_RECORD_DRAWER="bed")
        self.assertContains(fragment, 'data-bed-inspection')
        self.assertContains(fragment, "Held")
        self.assertContains(fragment, "Open")
        self.assertNotContains(fragment, student.full_name)

    def test_bed_fragment_reuses_canonical_scope_and_has_private_variant_headers(self):
        url = accommodation_url("bed-detail", self.bed)
        headers = {"HTTP_X_RECORD_DRAWER": "bed"}
        self.client.force_login(self.admin)
        response = self.client.get(url, **headers)
        self.assertContains(response, "Manage this bed")
        self.assertContains(response, self.room.full_code)
        self.assertContains(response, url)
        self.assertIn("no-store", response.headers["Cache-Control"])
        self.assertIn("X-Record-Drawer", response.headers["Vary"])
        self.assertNotContains(self.client.get(url), "data-bed-inspection")

        staff = self.make_staff("V9BED")
        self.client.force_login(staff)
        self.assertContains(self.client.get(url, **headers), "Manage this bed")
        foreign_url = accommodation_url("bed-detail", self.other_room.beds.first())
        self.assertEqual(self.client.get(foreign_url, **headers).status_code, 404)

        student = User.objects.create_student(date_of_birth=date(2000, 1, 1))
        student.is_claimed = True
        student.save(update_fields=["is_claimed"])
        self.client.force_login(student)
        self.assertEqual(self.client.get(url, **headers).status_code, 403)

    def test_inventory_paginates_without_per_room_or_bed_queries(self):
        self.client.force_login(self.admin)
        url = accommodation_url("floor-detail", self.floor)
        with CaptureQueriesContext(connection) as small:
            response = self.client.get(url)
        self.assertContains(response, accommodation_url("bed-detail", self.bed))
        self.assertNotContains(response, self.other_room.full_code)
        self.assertContains(response, "Schematic room layout ordered by room position.")

        Floor.objects.filter(pk=self.floor.pk).update(max_rooms_per_floor=28)
        for _ in range(25):
            RoomService.create_room(actor=self.admin, floor=self.floor)
        with CaptureQueriesContext(connection) as large:
            response = self.client.get(url)
        self.assertEqual(len(large), len(small))
        self.assertContains(response, 'class="dms-inventory-room"', count=25)
        self.assertContains(self.client.get(url, {"page": 2}), 'class="dms-inventory-room"', count=1)
        table = self.client.get(url, {"view": "table", "page": 2})
        self.assertContains(table, "Physical beds")
        self.assertNotContains(table, 'class="dms-inventory-room"')

    def test_floor_map_and_table_apply_the_same_scoped_bed_filters(self):
        foreign_bed = self.other_room.beds.first()
        self.room.beds.filter(position=2).update(status=Bed.Status.MAINTENANCE)
        second_floor = Floor.objects.create(building=self.building, floor_number=3, max_rooms_per_floor=2)
        self.client.force_login(self.make_staff("D3-STAFF"))
        url = accommodation_url("floor-detail", self.floor)
        for view in ("grid", "table"):
            with self.subTest(view=view), CaptureQueriesContext(connection) as queries:
                response = self.client.get(url, {
                    "view": view, "room": self.room.pk, "condition": Bed.Status.MAINTENANCE,
                })
                data = response.context["children"]
                room = data["page"][0]
                self.assertEqual([(bed.position, bed.state_label) for bed in room.inventory_beds], [(2, "Unavailable")])
                self.assertEqual((room.physical_bed_count, room.uncommitted_bed_count), (2, 1))
                self.assertNotContains(response, accommodation_url("bed-detail", foreign_bed))
                self.assertIn(
                    f"{accommodation_url('floor-detail', second_floor)}?view={view}&condition={Bed.Status.MAINTENANCE}",
                    [link for _, link in data["floor_links"]],
                )
            writes = ("INSERT", "UPDATE", "DELETE")
            self.assertFalse(any(query["sql"].lstrip().upper().startswith(writes) for query in queries))
        response = self.client.get(url, {"room": self.other_room.pk, "view": "table"})
        self.assertIn("room", response.context["children"]["filters"].errors)
        self.assertFalse(response.context["children"]["page"])
        self.assertEqual(self.client.get(accommodation_url("floor-detail", self.other_floor)).status_code, 404)

        directory = self.client.get(accommodation_url("bed-list"), {
            "room": self.room.pk, "q": "2", "status": Bed.Status.MAINTENANCE,
        })
        for key, view in (("inventory_url", "grid"), ("inventory_table_url", "table")):
            with self.subTest(view=view):
                inventory = self.client.get(directory.context[key]).context["children"]
                self.assertEqual(inventory["view"], view)
                room = inventory["page"][0]
                self.assertEqual(room.pk, self.room.pk)
                self.assertEqual([bed.position for bed in room.inventory_beds], [2])

    def test_location_filters_disambiguate_duplicate_buildings_and_preserve_ids(self):
        self.client.force_login(self.admin)
        harbor = Campus.objects.create(
            university=self.building.campus.university, name="Harbor Campus", code="HARBOR",
            country="CN", timezone="Asia/Shanghai",
        )
        Building.objects.filter(pk=self.other_building.pk).update(
            campus=harbor, name=self.building.name, building_number=self.building.building_number,
            code=self.building.code,
        )
        directory = self.client.get(accommodation_url("building-list"))
        campus_field = directory.context["filters"].fields["campus"]
        self.assertEqual([label for _, label in campus_field.choices], [
            "All campuses", "Harbor Campus", "River Campus",
        ])
        for route, parameter, record, expected in (
            ("floor", "building", self.other_building, self.other_floor),
            ("room", "floor", self.other_floor, self.other_room),
            ("bed", "room", self.other_room, self.other_room.beds.first()),
        ):
            with self.subTest(route=route):
                response = self.client.get(accommodation_url(f"{route}-list"), {parameter: record.pk})
                self.assertEqual(response.context["page_obj"][0].pk, expected.pk)
                field = response.context["filters"].fields[parameter]
                labels = {option.value: str(label) for option, label in field.choices if option}
                self.assertIn("Harbor Campus", labels[record.pk])
                self.assertEqual(len(labels), len(set(labels.values())))

    def test_inventory_keys_off_operational_positions_without_hiding_condition(self):
        self.client.force_login(self.admin)
        url = accommodation_url("floor-detail", self.floor)
        self.room.beds.filter(position=2).update(status=Bed.Status.MAINTENANCE)
        page = self.client.get(url).context["children"]["page"]
        self.assertEqual([bed.state_label for bed in page[0].inventory_beds], ["Available", "Unavailable"])
        Floor.objects.filter(pk=self.floor.pk).update(is_restricted=True)
        page = self.client.get(url).context["children"]["page"]
        self.assertEqual([bed.state_label for bed in page[0].inventory_beds], ["Unavailable", "Unavailable"])
        self.assertContains(self.client.get(url), "Condition Maintenance")

    def test_campus_modal_prefix_validation_and_origin(self):
        self.client.force_login(self.admin)
        campus = self.building.campus
        url = accommodation_url("campus-update", campus)
        directory = accommodation_url("campus-list") + "?q=River"
        dialog_url = url + "?" + urlencode({"dialog_origin": directory})
        fragment = self.client.get(dialog_url, HTTP_X_WORKSPACE_DIALOG="1")
        self.assertContains(fragment, 'name="workspace-dialog-timezone"')
        self.assertContains(fragment, 'data-edit-university=')
        self.assertNotContains(fragment, 'name="workspace-dialog-university"')
        self.assertIn("no-store", fragment["Cache-Control"])

        values = {
            "name": "", "code": campus.code, "country": "CN", "region_id": "none",
            "place_id": "other", "city": "Fictional locality", "timezone": "Asia/Shanghai",
            "address": "Fictional campus road",
        }
        invalid = self.client.post(dialog_url, {"workspace-dialog-" + k: v for k, v in values.items()})
        self.assertContains(invalid, "data-workspace-record-form", status_code=422)
        self.assertContains(invalid, "Fictional locality", status_code=422)
        self.assertEqual(invalid.context["workspace_form_origin"], directory)
        values["name"] = "River Campus Revised"
        self.assertRedirects(
            self.client.post(dialog_url, {"workspace-dialog-" + k: v for k, v in values.items()}),
            directory,
        )
        campus.refresh_from_db()
        self.assertEqual(campus.timezone, "Asia/Shanghai")

        unsafe = url + "?" + urlencode({"dialog_origin": "//external.invalid/"})
        self.assertNotContains(self.client.get(unsafe, HTTP_X_WORKSPACE_DIALOG="1"), "data-workspace-record-form")
        self.assertContains(self.client.get(url), 'name="timezone"')

    def test_manager_can_add_from_scoped_floor_detail_but_staff_cannot(self):
        parent = accommodation_url("floor-detail", self.floor)
        endpoint = accommodation_url("room-create")
        query = urlencode({"floor": self.floor.pk, "dialog_origin": parent + "?view=table"})
        self.client.force_login(self.make_staff("V5MANAGER", role=Staff.Role.BUILDING_MANAGER))
        fragment = self.client.get(endpoint + "?" + query, HTTP_X_WORKSPACE_DIALOG="1")
        self.assertContains(fragment, 'name="workspace-dialog-floor"')
        self.assertEqual(fragment.context["form"]["floor"].value(), self.floor.pk)
        self.assertRedirects(
            self.client.post(endpoint + "?" + query, {"workspace-dialog-floor": self.floor.pk}),
            parent + "?view=table",
        )
        self.assertEqual(self.client.get(accommodation_url("floor-detail", self.other_floor)).status_code, 404)
        self.client.force_login(self.make_staff("V5STAFF"))
        self.assertContains(self.client.get(parent), "Room and bed overview")
        self.assertEqual(self.client.get(endpoint + "?" + query, HTTP_X_WORKSPACE_DIALOG="1").status_code, 403)

    def test_generate_rooms_dialog_keeps_floor_context_and_validates_batch(self):
        manager = self.make_staff("GENMANAGER", role=Staff.Role.BUILDING_MANAGER)
        self.client.force_login(manager)
        origin = accommodation_url("floor-detail", self.floor) + "?view=table&match=room"
        endpoint = accommodation_url("room-generate")
        trigger = f'{endpoint}?floor={self.floor.pk}'
        floor_page = self.client.get(origin)
        self.assertContains(floor_page, f'href="{trigger}" class="btn btn-outline-secondary" data-workspace-dialog')
        self.assertContains(floor_page, "js/building-setup.js")

        dialog_url = endpoint + "?" + urlencode({"floor": self.floor.pk, "dialog_origin": origin})
        fragment = self.client.get(dialog_url, HTTP_X_WORKSPACE_DIALOG="1")
        self.assertContains(fragment, 'name="workspace-dialog-count"')
        self.assertContains(fragment, 'id="generation-summary"')
        self.assertContains(fragment, "Confirm room generation")

        payload = {"workspace-dialog-floor": self.floor.pk, "workspace-dialog-count": 3}
        invalid = self.client.post(dialog_url, payload)
        self.assertContains(invalid, "data-workspace-record-form", status_code=422)
        self.assertTrue(invalid.context["workspace_form_dialog"])
        self.assertEqual(self.floor.rooms.count(), 1)

        self.assertRedirects(
            self.client.post(dialog_url, {**payload, "workspace-dialog-count": 2}),
            origin,
        )
        self.assertEqual(self.floor.rooms.count(), 3)
        self.assertEqual(Bed.objects.for_floor(self.floor).count(), 6)
        self.assertContains(self.client.get(trigger), 'name="count"')

        self.client.force_login(self.make_staff("GENSTAFF"))
        self.assertNotContains(self.client.get(origin), "Generate rooms")
        self.assertEqual(self.client.get(dialog_url, HTTP_X_WORKSPACE_DIALOG="1").status_code, 403)

    def test_invalid_parent_count_and_position_leave_inventory_unchanged(self):
        self.client.force_login(self.admin)
        url = accommodation_url("room-generate")
        for count in (0, RoomService.MAX_ROOMS_PER_REQUEST + 1, 3):
            response = self.client.post(url, {"floor": self.floor.pk, "count": count})
            self.assertEqual(response.status_code, 200)
            self.assertTrue(response.context["form"].errors)
        self.assertEqual(self.floor.rooms.count(), 1)
        self.assertEqual(Bed.objects.for_floor(self.floor).count(), 2)
        response = self.client.post(accommodation_url("bed-update-position", self.bed), {"position": 99})
        self.assertTrue(response.context["form"].non_field_errors())
        self.assertEqual(Bed.objects.get(pk=self.bed.pk).position, 1)

    def test_batch_creates_rooms_and_beds_together(self):
        self.client.force_login(self.admin)
        self.post_and_follow("room-generate", {"floor": self.floor.pk, "count": 2})
        self.assertEqual(list(self.floor.rooms.values_list("position", flat=True)), [1, 2, 3])
        self.assertEqual(Bed.objects.for_floor(self.floor).count(), 6)

    def test_generation_accepts_thirteen_remaining_positions(self):
        self.floor.max_rooms_per_floor = 14
        self.floor.save(update_fields=["max_rooms_per_floor"])
        self.client.force_login(self.admin)
        self.post_and_follow("room-generate", {"floor": self.floor.pk, "count": 13})
        self.assertEqual(list(self.floor.rooms.values_list("position", flat=True)), list(range(1, 15)))
        self.assertEqual(Bed.objects.for_floor(self.floor).count(), 28)

    def test_generation_rejects_excessive_bed_batch_before_creating_rooms(self):
        self.floor.max_rooms_per_floor = RoomService.MAX_ROOMS_PER_REQUEST + 1
        self.floor.save(update_fields=["max_rooms_per_floor"])
        configuration = BedConfiguration.objects.create(name="Five beds", bed_count=5)
        with self.assertRaises(ValidationError):
            RoomService.generate_rooms(
                actor=self.admin, floor=self.floor,
                count=RoomService.MAX_BEDS_PER_REQUEST // configuration.bed_count + 1,
                bed_configuration_override=configuration,
            )
        self.assertEqual(self.floor.rooms.count(), 1)
        self.assertEqual(Bed.objects.for_floor(self.floor).count(), 2)

    def test_bulk_setup_restores_form_errors_and_rejects_replay(self):
        self.client.force_login(self.admin)
        url = accommodation_url("building-setup", self.building)
        configuration = BedConfiguration.objects.create(name="Setup triple", bed_count=3)
        payload = {
            "review": self.client.get(url).context["form"]["review"].value(),
            "floor_count": 2, "max_rooms_per_floor": 5, "rooms_per_floor": 2,
            "gender_configuration": Floor.GenderConfiguration.FEMALE,
            "bed_configuration_override": configuration.pk,
        }
        self.assertContains(self.client.post(url, {**payload, "floor_count": 4}), "remaining floor slots")
        with patch.object(RoomService, "create_room", side_effect=ConflictError("Simulated room failure")):
            self.assertContains(self.client.post(url, payload), "Simulated room failure")
        self.assertEqual(self.building.floors.count(), 1)

        self.assertRedirects(self.client.post(url, payload), accommodation_url("building-detail", self.building))
        floors = self.building.floors.exclude(pk=self.floor.pk).order_by("floor_number")
        self.assertEqual(list(floors.values_list("floor_number", flat=True)), [2, 3])
        for floor in floors:
            self.assertEqual(floor.max_rooms_per_floor, 5)
            self.assertEqual(floor.gender_configuration, Floor.GenderConfiguration.FEMALE)
            self.assertEqual(floor.bed_configuration_override, configuration)
            self.assertEqual(list(floor.rooms.values_list("position", flat=True)), [1, 2])
            self.assertEqual(Bed.objects.for_floor(floor).count(), 6)
        self.assertContains(self.client.post(url, payload), "Floor inventory changed")
        self.assertEqual(self.floor.rooms.count(), 1)

        manager = self.make_staff("SETUPMGR", Staff.Role.BUILDING_MANAGER)
        self.client.force_login(manager)
        payload.update(
            review=self.client.get(url).context["form"]["review"].value(),
            floor_count=1, rooms_per_floor=0, bed_configuration_override="",
        )
        self.assertEqual(self.client.post(accommodation_url("building-setup", self.other_building), payload).status_code, 404)
        self.assertEqual(self.client.post(url, payload).status_code, 302)
        self.assertEqual(self.building.floors.get(floor_number=4).rooms.count(), 0)
        self.client.force_login(self.make_staff("SETUPWORK"))
        self.assertEqual(self.client.post(url, payload).status_code, 403)

    def test_campus_location_choices_validate_country_and_region(self):
        fixture = {
            "regions": {"24": "Shanxi", "22": "Beijing"},
            "places": {"24": [["1805268", "Jinzhong", "Jinzhong", "Asia/Shanghai"]]},
        }
        self.client.force_login(self.admin)
        university = self.building.campus.university
        self.client.post(reverse("university:university-update", args=[university.pk]), {
            "name": university.name, "code": university.code, "default_timezone": "America/New_York",
        })
        university.refresh_from_db()
        self.assertEqual(university.default_timezone, "America/New_York")
        url = accommodation_url("campus-create")
        payload = {
            "university": university.pk, "name": "Garden Campus", "code": "GARDEN",
            "address": "College Road", "country": "CN", "region_id": "24",
            "place_id": "1805268", "timezone": "Asia/Shanghai",
        }
        with patch("apps.accommodations.geography.country_data", return_value=fixture):
            result = self.client.get(accommodation_url("campus-locations"), {
                "country": "CN", "region": "24", "university": university.pk,
            }).json()
            self.assertEqual(result["places"][0][3], "Asia/Shanghai")
            self.assertEqual(result["default"], "America/New_York")
            bad = self.client.post(url, {**payload, "region_id": "22", "timezone": "invalid"})
            self.assertIn("place_id", bad.context["form"].errors)
            self.assertIn("timezone", bad.context["form"].errors)
            self.assertEqual(self.client.post(url, payload).status_code, 302)
        campus = university.campuses.get(code="GARDEN")
        self.assertEqual((campus.province, campus.city, campus.timezone), ("Shanxi", "Jinzhong", "Asia/Shanghai"))
        self.assertEqual(self.client.post(url, {
            **payload, "name": "Other Campus", "code": "OTHER", "country": "US",
            "region_id": "none", "place_id": "other", "city": "Unlisted Township",
            "timezone": "America/Chicago",
        }).status_code, 302)
        self.assertEqual(university.campuses.get(code="OTHER").province, "")
        inherited = CampusService.create_campus(
            actor=self.admin, university=university, name="Legacy callers", code="LEGACY",
            city="Provincetown", address="Test campus road", country="US",
        )
        self.assertEqual(inherited.timezone, "America/New_York")
        university_url = reverse("university:university-update", args=[university.pk])
        self.assertEqual(self.client.post(university_url, {
            "name": university.name, "code": university.code,
        }).status_code, 302)
        university.refresh_from_db()
        self.assertEqual(university.default_timezone, "America/New_York")
        self.assertEqual(self.client.post(reverse("university:university-update", args=[university.pk]), {
            "name": university.name, "code": university.code, "default_timezone": "",
        }).status_code, 302)
        university.refresh_from_db()
        self.assertEqual(university.default_timezone, "")
        campus.refresh_from_db()
        self.assertEqual(campus.timezone, "Asia/Shanghai")


class ConcurrentRoomGenerationTests(TransactionTestCase):
    def test_competing_setup_submissions_only_generate_one_inventory(self):
        self.assertEqual(connection.vendor, "postgresql")
        actor = User.objects.create_superuser(email="setup-concurrency@example.test", password="TestFixturesOnly123!")
        building = make_hierarchy().building
        inventory = BuildingSetupService.inventory(building)
        configuration = building.default_bed_configuration
        start = Barrier(2, timeout=5)

        def generate():
            try:
                with connections["default"].cursor() as cursor:
                    cursor.execute("SET lock_timeout = '5s'")
                    cursor.execute("SET statement_timeout = '10s'")
                start.wait()
                return BuildingSetupService.generate(
                    actor=actor, building=building, floor_count=3, max_rooms_per_floor=2,
                    rooms_per_floor=1, gender_configuration=None, bed_configuration_override=None,
                    expected_inventory=inventory, expected_configuration=[configuration.pk, 2],
                )
            except ConflictError:
                return "stale"
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=2) as executor:
            submissions = [executor.submit(generate) for _ in range(2)]
            results = [submission.result(timeout=20) for submission in submissions]

        self.assertCountEqual(results, [(3, 3, 6), "stale"])
        audit = AuditRecord.objects.get(event="inventory.building_generated", reference=str(building.pk))
        self.assertEqual(audit.actor_reference, str(actor.pk))
        self.assertEqual(audit.context["details"], {"floor_count": 3, "room_count": 3, "bed_count": 6})
        self.assertEqual(list(building.floors.order_by("floor_number").values_list("floor_number", flat=True)), [1, 2, 3, 4])
        self.assertEqual(Bed.objects.for_building(building).count(), 6)

    def test_competing_batches_allocate_unique_positions_and_roll_back_loser(self):
        self.assertEqual(connection.vendor, "postgresql")
        actor = User.objects.create_superuser(email="phase7-concurrency@example.test", password="TestFixturesOnly123!")
        floor = make_hierarchy()
        start = Barrier(2, timeout=5)

        def create_batch():
            try:
                with connections["default"].cursor() as cursor:
                    cursor.execute("SET lock_timeout = '5s'")
                    cursor.execute("SET statement_timeout = '10s'")
                start.wait()
                try:
                    rooms = RoomService.generate_rooms(actor=actor, floor=floor, count=2)
                except DomainError as error:
                    return error.message
                return [room.position for room in rooms]
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=2) as executor:
            requests = [executor.submit(create_batch) for _ in range(2)]
            results = [request.result(timeout=20) for request in requests]

        self.assertIn([1, 2], results)
        self.assertEqual(sum(isinstance(result, str) for result in results), 1)
        self.assertEqual(list(Room.objects.filter(floor=floor).values_list("position", flat=True)), [1, 2])
        self.assertEqual(Bed.objects.for_floor(floor).count(), 4)
