from datetime import date, timedelta
from zoneinfo import ZoneInfo

from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import User
from apps.accommodations.models import Bed, BedConfiguration, Building, Campus, Floor, Room
from apps.accommodations.services.room_service import RoomService
from apps.assignments.models import AllocationRequest, Assignment
from apps.assignments.services.allocation_service import AllocationService
from apps.assignments.services.assignment_service import AssignmentService
from apps.assignments.services.transfer_service import TransferService
from apps.assignments.tests import LifecycleFixtures, make_staff, make_student
from apps.bookings.models import BookingHold, BookingParticipant, BookingPeriod, BookingRequest
from apps.bookings.services.booking_service import BookingService
from apps.bookings.services.roommate_group_service import save_roommate_group
from apps.bookings.tests import BookingFixtures
from apps.profiles.staff.models.staff_models import Staff
from apps.profiles.student.services.building_placement_service import BuildingPlacementService


class DashboardTests(BookingFixtures, TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.set_up_booking_data()
        cls.other_building = Building.objects.create(
            campus=cls.campus, name="Separate Hall", code="OTHER", building_number="12",
            student_population=cls.building.student_population,
            gender_policy=cls.building.gender_policy, max_floors=2,
            default_bed_configuration=cls.building.default_bed_configuration,
        )
        cls.other_floor = Floor.objects.create(
            building=cls.other_building, floor_number=1, max_rooms_per_floor=2,
        )
        cls.other_room = RoomService.create_room(actor=cls.admin, floor=cls.other_floor)

    def overview(self, actor, **query):
        self.client.force_login(actor)
        response = self.client.get(reverse("accounts:dashboard"), query)
        self.assertEqual(response.status_code, 200)
        return response

    def test_role_separation_and_links(self):
        booking = self.submit()
        self.assertContains(self.overview(self.organizer.user), self.student_url("detail", booking))
        self.assertNotContains(self.overview(self.competitor.user), self.student_url("detail", booking))
        self.assertNotContains(self.overview(self.competitor.user), self.organizer.student_id)
        outside_period = BookingPeriod.objects.create(
            building=self.other_building, name="Separate intake",
            opens_at=self.period.opens_at, closes_at=self.period.closes_at,
        )
        outside_booking = BookingRequest.objects.create(
            applicant=self.invitee, room=self.other_room, period=outside_period,
            planned_check_in=self.day, expires_at=timezone.now() + timedelta(hours=2),
        )
        outside_detail = reverse(
            "bookings:staff_booking_detail", args=[self.other_building.pk, outside_booking.pk],
        )
        for actor, role, capacity, can_review in (
            (self.staff, "Building staff", 2, False),
            (self.manager, "Building manager", 2, True),
            (self.admin, "Global administrator", 4, True),
        ):
            with self.subTest(role=role):
                response = self.overview(actor, building=self.other_building.pk, scope="all")
                self.assertEqual(response.context["dashboard_role"], role)
                self.assertEqual(response.context["bed_metrics"]["physical"], capacity)
                self.assertEqual("Checkout requests" in {
                    row["label"] for row in response.context["assignment_work"]
                }, can_review)
                self.assertEqual("institution_totals" in response.context, actor == self.admin)
                self.assertContains(response, self.staff_url("detail", booking))
                if actor == self.admin:
                    self.assertContains(response, outside_detail)
                    self.assertEqual(response.context["decision_queues"][0]["count"], 2)
                else:
                    self.assertNotContains(response, outside_detail)
                    self.assertEqual(self.client.get(outside_detail).status_code, 404)
                    self.assertNotContains(response, self.other_building.name)
                    self.assertNotContains(response, 'href="' + reverse("profiles:student-list") + '"')
                    queue = response.context["decision_queues"][0]
                    self.assertEqual(self.client.get(queue["url"]).context["paginator"].count, queue["count"])
                    self.assertEqual(self.client.get(self.staff_url("detail", booking)).context["can_review"], can_review)

        periods = self.staff_url("period_list")
        self.assertNotContains(self.overview(self.staff), periods)
        self.assertContains(self.overview(self.manager), periods)
        self.assertEqual(self.client.get(periods).status_code, 200)

    def test_limited_accounts_and_login_redirect(self):
        url = reverse("accounts:dashboard")
        self.assertRedirects(
            self.client.get(url), reverse("accounts:login", query={"next": url}),
            fetch_redirect_response=False,
        )
        missing_student = User.objects.create_student(date_of_birth=date(2003, 1, 1))
        missing_student.is_claimed = True
        missing_student.save(update_fields=["is_claimed"])
        missing_staff = User.objects.create_staff(date_of_birth=date(1990, 1, 1))
        missing_staff.is_claimed = True
        missing_staff.is_staff = True
        missing_staff.save(update_fields=["is_claimed", "is_staff"])
        suspended_profile = make_staff(
            "INACTIVE", self.building, Staff.Role.BUILDING_STAFF, status=Staff.Status.INACTIVE,
        )
        User.objects.filter(pk=self.manager.pk).update(accountStatus=User.AccountStatus.SUSPENDED)
        User.objects.filter(pk=self.invitee.user_id).update(is_claimed=False)
        for actor in (missing_student, missing_staff, suspended_profile):
            with self.subTest(actor=actor.pk):
                response = self.overview(actor, scope="all")
                self.assertContains(response, "Limited workspace")
                self.assertNotContains(response, "Bed inventory and commitments")
                self.assertNotContains(response, self.building.name)
                self.assertNotContains(response, "Current accommodation")

        for actor in (self.manager, self.invitee.user):
            self.client.force_login(actor)
            self.assertRedirects(
                self.client.get(url), reverse("accounts:login", query={"next": url}),
                fetch_redirect_response=False,
            )

    def test_invitation_uses_snapshot_and_get_never_releases_capacity(self):
        booking = self.submit(group=True)
        save_roommate_group(
            actor=self.organizer.user, group_id=self.group.pk, name=self.group.name,
            roommate_numbers={self.competitor.student_id},
        )
        invitation = self.student_url("invitation", booking)
        response = self.overview(self.invitee.user)
        self.assertEqual(response.context["booking_value"], "None")
        self.assertEqual(response.context["invitation_count"], 1)
        self.assertContains(response, invitation)
        self.assertContains(response, "Your response is pending.")
        self.assertEqual(self.client.get(invitation).status_code, 200)
        response = self.overview(self.competitor.user)
        self.assertNotContains(response, self.student_url("detail", booking))
        self.assertNotContains(response, self.organizer.student_id)
        self.assertNotContains(response, self.organizer.user.date_of_birth.isoformat())
        self.assertFalse(BookingHold.objects.exists())

        self.accept(booking)
        response = self.overview(self.invitee.user)
        self.assertEqual(response.context["booking_value"], "Under review")
        self.assertEqual(response.context["invitation_count"], 0)
        self.assertContains(response, "You accepted this invitation.")
        BookingRequest.objects.filter(pk=booking.pk).update(
            submitted_at=timezone.now() - timedelta(hours=2),
            expires_at=timezone.now() - timedelta(hours=1),
        )
        snapshots = list(BookingRequest.objects.values()), list(BookingHold.objects.values())
        response = self.overview(self.manager)
        self.assertEqual(response.context["bed_metrics"]["held"], 2)
        self.assertEqual(response.context["bed_metrics"]["uncommitted"], 0)
        self.assertEqual(response.context["booking_stages"][-1][1], 1)
        self.assertEqual(list(response.context["recent_bookings"]), [])
        response = self.overview(self.invitee.user)
        self.assertContains(response, "Deadline passed")
        self.assertEqual(response.context["booking_value"], "Closure pending")
        self.assertEqual(response.context["invitation_count"], 0)
        self.assertEqual(snapshots, (list(BookingRequest.objects.values()), list(BookingHold.objects.values())))

    def test_actionable_invitation_total_is_scoped_and_not_limited_to_preview(self):
        now = timezone.now()
        year = self.organizer.campus_assignments.first().academic_year
        self.submit(group=True)
        self.client.force_login(self.invitee.user)
        url = reverse("accounts:dashboard")
        with CaptureQueriesContext(connection) as baseline:
            self.client.get(url)
        for index in range(7):
            applicant = make_student(f"INVITE{index}", self.campus, year)
            booking = BookingRequest.objects.create(
                applicant=applicant, room=self.room, period=self.period,
                status=BookingRequest.Status.AWAITING_STUDENT_CONFIRMATION,
                planned_check_in=self.day, submitted_at=now - timedelta(hours=2),
                expires_at=now + timedelta(hours=1 if index != 6 else -1),
            )
            BookingParticipant.objects.create(
                booking=booking, student=self.invitee,
                consent_status=BookingParticipant.ConsentStatus.PENDING,
            )
        with CaptureQueriesContext(connection) as populated:
            response = self.client.get(url)
        self.assertEqual(response.context["invitation_count"], 7)
        self.assertEqual(len(response.context["invitations"]), 5)
        self.assertEqual(len(populated), len(baseline))
        self.assertEqual(self.overview(self.competitor.user).context["invitation_count"], 0)

    def test_student_primary_action_tracks_readiness_and_current_request(self):
        actor = self.competitor.user
        campus_placement = self.competitor.campus_assignments.get()
        campus_placement.building_placements.all().delete()
        response = self.overview(actor)
        self.assertEqual(response.context["past_stay_count"], 0)
        self.assertEqual(response.context["transfer_count"], 0)
        self.assertEqual(response.context["academic_campus"], self.campus)
        self.assertEqual(response.context["primary_action"][1], response.context["readiness_url"])

        BuildingPlacementService.authorize(
            actor=self.admin, student=self.competitor, building=self.building,
            start_date=self.day, reason="Reviewed future building authorization",
        )
        response = self.overview(actor)
        self.assertEqual(response.context["primary_action"][1], reverse("bookings:student_booking_create"))
        booking = self.submit(student=self.competitor)
        response = self.overview(actor)
        self.assertEqual(response.context["primary_action"][1], self.student_url("detail", booking))
        self.assertEqual(response.context["booking_value"], "Under review")

    def test_physical_inventory_and_effective_positions(self):
        self.submit()
        withheld_room = RoomService.create_room(actor=self.admin, floor=self.floor)
        Bed.objects.filter(room=withheld_room, position=1).update(status=Bed.Status.MAINTENANCE)
        Bed.objects.filter(room=withheld_room, position=2).update(status=Bed.Status.RETIRED)
        Bed.objects.filter(room=self.other_room, position=1).update(status=Bed.Status.OUT_OF_SERVICE)
        single = BedConfiguration.objects.create(name="Single", bed_count=1)
        Room.objects.filter(pk=self.other_room.pk).update(bed_configuration_override=single)
        counts = self.overview(self.admin).context["bed_metrics"]
        self.assertEqual(counts, {
            "physical": 5, "occupied": 0, "reserved": 0, "held": 1,
            "uncommitted": 1, "maintenance": 1, "out_of_service": 1,
            "retired": 1, "unavailable_positions": 1,
        })
        Floor.objects.filter(pk=self.floor.pk).update(is_restricted=True)
        Building.objects.filter(pk=self.other_building.pk).update(is_active=False)
        counts = self.overview(self.admin).context["bed_metrics"]
        self.assertEqual(counts["uncommitted"], 0)
        self.assertEqual(counts["unavailable_positions"], 3)

    def test_closed_bookings_and_administrative_proposals(self):
        self.set_strategy(AllocationRequest.AllocationStrategy.MANUAL)
        booking = self.submit()
        BookingService.withdraw_solo(actor=self.organizer.user, booking_id=booking.pk)
        proposal = AllocationService.prepare_manual_allocation(
            actor=self.staff, students=[self.organizer], building=self.building,
            selected_beds_by_student={self.organizer.pk: self.room.beds.get(position=1).pk},
            expected_check_in=self.day, check_in_deadline=self.day,
        )
        overview = self.overview(self.manager)
        self.assertEqual(overview.context["decision_queues"][0]["count"], 0)
        self.assertEqual(overview.context["bed_metrics"]["uncommitted"], 2)
        self.assertEqual(overview.context["bed_metrics"]["reserved"], 0)
        confirmation = overview.context["decision_queues"][3]
        self.assertEqual(confirmation["count"], 1)
        self.assertEqual(self.client.get(confirmation["url"]).context["paginator"].count, 1)
        url = reverse("assignments:allocation-request-detail", args=[proposal.pk])
        self.assertContains(overview, url)
        self.assertTrue(self.client.get(url).context["can_approve"])
        self.overview(self.staff)
        self.assertFalse(self.client.get(url).context["can_approve"])
        # The student dashboard now previews the latest closed booking too.
        student_overview = self.overview(self.organizer.user)
        self.assertIsNone(student_overview.context["current_booking"])
        self.assertContains(student_overview, self.student_url("detail", booking))
        self.assertContains(
            self.client.get(reverse("bookings:student_booking_list", query={"section": "history"})),
            self.student_url("detail", booking),
        )

    def test_legacy_reconciliation_is_separate_from_administrative_proposals(self):
        self.set_strategy(AllocationRequest.AllocationStrategy.MANUAL)
        booking = self.submit(group=True)
        self.accept(booking)
        self.legacy_approval(booking, AllocationRequest.AllocationStrategy.MANUAL)
        overview = self.overview(self.manager)
        self.assertEqual(overview.context["booking_stages"][1][1], 1)
        self.assertEqual(overview.context["decision_queues"][3]["count"], 0)
        self.assertEqual(overview.context["bed_metrics"]["held"], 2)
        self.assertEqual(overview.context["bed_metrics"]["reserved"], 0)
        url = self.staff_url("detail", booking)
        self.assertContains(overview, url)
        self.assertTrue(self.client.get(url).context["can_confirm"])
        self.overview(self.staff)
        self.assertFalse(self.client.get(url).context["can_confirm"])

    def test_building_floor_switching_and_effective_configuration(self):
        floor = Floor.objects.create(building=self.building, floor_number=2, max_rooms_per_floor=2)
        room = RoomService.create_room(actor=self.admin, floor=floor)
        override = BedConfiguration.objects.create(name="Accessible single", bed_count=1)
        Room.objects.filter(pk=room.pk).update(bed_configuration_override=override)
        self.submit()
        for actor in (self.manager, self.staff):
            with self.subTest(actor=actor.pk):
                response = self.overview(actor, floor=floor.pk, building=self.other_building.pk)
                self.assertEqual(response.context["floor_workspace"]["floor"], floor)
                self.assertContains(response, override.name)
                self.assertContains(response, "1 available")
                self.assertNotIn(b" configured ", response.content.split(b"dms-inventory-rooms", 1)[1].split(b"dms-inventory-legend", 1)[0])
                self.assertNotContains(response, self.other_building.name)
                self.assertEqual(bool(response.context["decision_cards"]), actor == self.manager)
                for card in response.context["quick_actions"]:
                    self.assertEqual(self.client.get(card["url"]).status_code, 200)
                response = self.overview(actor, floor=self.floor.pk)
                self.assertEqual(response.context["floor_workspace"]["floor"], self.floor)
                self.assertNotContains(response, override.name)

    def test_empty_building(self):
        worker = make_staff("EMPTY", self.other_building, Staff.Role.BUILDING_STAFF)
        self.other_room.beds.all().delete()
        self.assertEqual(set(self.overview(worker).context["bed_metrics"].values()), {0})
        manager = make_staff("EMPTYMGR", self.other_building, Staff.Role.BUILDING_MANAGER)
        response = self.overview(manager)
        self.assertContains(response, "No physical beds")
        self.assertNotContains(response, "<meter")

    def test_admin_comparison_uses_physical_bed_denominator(self):
        Bed.objects.filter(room=self.other_room).update(status=Bed.Status.RETIRED)
        response = self.overview(self.admin)
        rows = response.context["building_occupancy"]
        self.assertEqual(sum(row["physical"] for row in rows), response.context["bed_metrics"]["physical"])
        self.assertEqual(next(row for row in rows if row["scope_id"] == self.other_building.pk)["physical"], 0)
        self.assertEqual(list(response.context["campus_occupancy"])[0]["physical"], 2)
        self.assertContains(response, "No physical beds")

    def test_admin_control_centre_dependent_inventory_and_status_distribution(self):
        booking = self.submit()
        second_campus = Campus.objects.create(
            university=self.campus.university, name="North Campus", code="NORTH", country="CN",
            timezone=self.campus.timezone,
        )
        self.other_building.campus = second_campus
        self.other_building.save(update_fields=["campus"])
        response = self.overview(self.admin, campus=second_campus.pk, building=self.building.pk, floor=self.floor.pk)
        workspace = response.context["floor_workspace"]
        self.assertEqual(workspace["building"], self.other_building)
        self.assertEqual(workspace["floor"], self.other_floor)
        self.assertEqual(list(workspace["page"]), [self.other_room])
        self.assertEqual(response.context["booking_distribution"]["total"], 1)
        self.assertEqual(response.context["booking_distribution"]["rows"][0]["code"], booking.status)
        self.assertEqual(response.context["bed_metrics"]["held"], 1)
        self.assertEqual(response.context["operational_capacity"], 4)
        self.assertContains(response, "Accommodation control centre")
        self.assertContains(response, reverse("accommodation:bed-detail", args=[self.other_room.beds.first().pk]))
        self.assertEqual(self.overview(self.manager, building=self.other_building.pk, floor=self.other_floor.pk).context["floor_workspace"]["building"], self.building)

    def test_admin_floor_preview_is_bounded_without_query_growth(self):
        self.client.force_login(self.admin)
        url = reverse("accounts:dashboard", query={"campus": self.campus.pk, "building": self.building.pk, "floor": self.floor.pk})
        self.floor.max_rooms_per_floor = 20
        self.floor.save(update_fields=["max_rooms_per_floor"])
        with CaptureQueriesContext(connection) as baseline:
            self.client.get(url)
        RoomService.generate_rooms(actor=self.admin, floor=self.floor, count=13)
        with CaptureQueriesContext(connection) as populated:
            response = self.client.get(url)
        self.assertEqual(len(response.context["floor_workspace"]["page"]), 12)
        self.assertEqual(len(populated), len(baseline))

    def test_preview_bound_and_query_count(self):
        self.submit()
        self.client.force_login(self.manager)
        url = reverse("accounts:dashboard")
        with CaptureQueriesContext(connection) as baseline:
            self.client.get(url)
        for index in range(8):
            student = make_student(f"PREVIEW{index}", self.campus, self.organizer.campus_assignments.first().academic_year)
            BookingRequest.objects.create(
                applicant=student, room=self.room, period=self.period,
                planned_check_in=self.day, expires_at=timezone.now() + timedelta(hours=2),
            )
        with CaptureQueriesContext(connection) as populated:
            response = self.client.get(url)
        self.assertEqual(len(response.context["recent_bookings"]), 5)
        self.assertEqual(response.context["decision_queues"][0]["count"], 9)
        self.assertEqual(len(populated), len(baseline))


class DashboardAssignmentTests(LifecycleFixtures, TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.make_lifecycle_fixtures()

    def get_dashboard(self, actor):
        self.client.force_login(actor)
        return self.client.get(reverse("accounts:dashboard"))

    def test_admin_reception_preview_matches_operational_queues(self):
        departure = self.occupied()
        AssignmentService.request_checkout(actor=self.student.user, assignment=departure, requested_checkout_date=self.day)
        student = make_student("DASHARRIVE", self.building.campus, self.year, building=self.building, actor=self.admin)
        arrival = self.reserve(student)
        response = self.get_dashboard(self.admin)
        self.assertEqual(response.context["expected_arrivals"], [arrival])
        self.assertEqual(response.context["expected_departures"], [departure])
        for queue in ("arrivals", "departures"):
            reception = self.client.get(reverse("assignments:reception", query={"queue": queue}))
            self.assertEqual(reception.context["page_obj"].paginator.count, response.context["reception_counts"][queue])
        self.assertContains(response, reverse("assignments:assignment-detail", args=[arrival.pk]))
        self.assertContains(response, reverse("assignments:assignment-detail", args=[departure.pk]))
        self.assertTrue(response.context["recent_activity"])
        self.assertEqual(self.client.get(reverse("audit:detail", args=[response.context["recent_activity"][0]["pk"]])).status_code, 200)
        self.assertNotIn("recent_activity", self.get_dashboard(self.manager).context)

    def test_staff_reception_today_tabs_match_filtered_queues(self):
        departure = self.occupied()
        AssignmentService.request_checkout(actor=self.student.user, assignment=departure, requested_checkout_date=self.day)
        student = make_student("DASHDESK", self.building.campus, self.year, building=self.building, actor=self.admin)
        arrival = self.reserve(student)
        self.client.force_login(self.staff)
        for desk, record in (("arrivals", arrival), ("departures", departure)):
            response = self.client.get(reverse("accounts:dashboard"), {"desk": desk})
            self.assertEqual(response.context["desk_rows"], [record])
            self.assertEqual(response.context["reception_counts"][desk], 1)
            self.assertContains(response, reverse("assignments:assignment-detail", args=[record.pk]))
            queue = self.client.get(response.context[f"{desk}_url"])
            self.assertEqual(queue.context["page_obj"].paginator.count, 1)
        self.assertNotContains(response, "Needs your decision")

    def test_approved_transfer_keeps_source_and_destination_distinct(self):
        source = self.occupied()
        transfer = TransferService.approve_transfer(
            actor=self.manager, transfer_request=self.transfer(source), approved_move_date=self.day,
        )
        student_view = self.get_dashboard(self.student.user)
        self.assertEqual(student_view.context["transfer_count"], 1)
        self.assertContains(student_view, "Current stay")
        self.assertContains(student_view, "Transfer destination")
        self.assertContains(student_view, reverse("assignments:assignment-detail", args=[source.pk]))
        statuses = {row.status for row in student_view.context["placements"]}
        self.assertEqual(statuses, {Assignment.Status.CHECKED_IN, Assignment.Status.RESERVED})
        destination = Assignment.objects.get(transfer_request=transfer)
        self.assertEqual(self.client.get(reverse("assignments:assignment-detail", args=[destination.pk])).status_code, 200)
        overview = self.get_dashboard(self.manager)
        counts = overview.context["bed_metrics"]
        self.assertEqual((counts["occupied"], counts["reserved"], counts["uncommitted"]), (1, 1, 0))
        for state in ("occupied", "reserved", "held"):
            url = reverse("accommodation:bed-list", query={"commitment": state})
            self.assertContains(self.get_dashboard(self.staff), url)
            self.assertEqual(self.client.get(url).context["page_obj"].paginator.count, counts[state])
        self.client.force_login(self.manager)
        for queue in overview.context["assignment_work"]:
            self.assertEqual(self.client.get(queue["url"]).context["paginator"].count, queue["count"])
        self.assertEqual(overview.context["assignment_work"][0]["count"], 0)
        self.assertEqual(overview.context["assignment_work"][2]["count"], 1)

    def test_historical_reservations_and_stays_do_not_commit_the_bed(self):
        for _ in range(2):
            assignment = self.reserve()
            response = self.get_dashboard(self.student.user)
            self.assertContains(response, "Reserved accommodation")
            self.assertContains(response, "Check-in deadline")
            AssignmentService.cancel_reservation(actor=self.manager, assignment=assignment, reason="Changed plans")
        occupied = self.occupied()
        checkout = AssignmentService.request_checkout(
            actor=self.student.user, assignment=occupied, requested_checkout_date=self.day,
        )
        AssignmentService.resolve_checkout_request(
            actor=self.manager, checkout_request=checkout, approve=True, departure_confirmed=True,
        )
        counts = self.get_dashboard(self.manager).context["bed_metrics"]
        self.assertEqual((counts["physical"], counts["reserved"], counts["uncommitted"]), (2, 0, 2))
        self.assertEqual(counts["occupied"], 0)
        response = self.get_dashboard(self.student.user)
        self.assertEqual(response.context["past_stay_count"], 1)
        self.assertEqual(self.client.get(response.context["assignment_history_url"]).context["paginator"].count, 3)

    def test_deadline_work_follows_campus_date(self):
        assignment = self.reserve()
        now = timezone.now()
        west = ZoneInfo("Etc/GMT+12")
        east = ZoneInfo("Pacific/Kiritimati")
        deadline = timezone.localdate(now, west)
        Assignment.objects.filter(pk=assignment.pk).update(
            expected_check_in=deadline, check_in_deadline=deadline, grace_period_days=0,
        )
        for zone, arrivals, overdue in ((west, 1, 0), (east, 0, 1)):
            with self.subTest(zone=str(zone)):
                Campus.objects.filter(pk=self.building.campus_id).update(
                    timezone=str(zone),
                )
                overview = self.get_dashboard(self.manager)
                for queue, expected in zip(overview.context["assignment_work"], (arrivals, overdue)):
                    self.assertEqual(queue["count"], expected)
                    self.assertEqual(self.client.get(queue["url"]).context["paginator"].count, expected)
