from concurrent.futures import ThreadPoolExecutor
from io import StringIO
from threading import Barrier
from unittest.mock import patch
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from django.core.management import call_command
from django.db import connection, connections, transaction
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase
from django.test import Client, TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import User
from apps.accommodations.models import Bed, BedConfiguration, Building, Campus, Floor
from apps.accommodations.services.room_service import RoomService
from apps.accommodations.tests import make_hierarchy
from apps.assignments.models import AllocationRequest, Assignment
from apps.assignments.services.allocation_service import AllocationService
from apps.assignments.services.assignment_service import AssignmentService
from apps.assignments.tests import make_staff, make_student, make_year
from apps.bookings.forms import GroupBookingAllocationConfirmationForm
from apps.bookings.models.booking_models import (
    BookingHold,
    BookingParticipant,
    BookingPeriod,
    BookingRequest,
)
from apps.bookings.models.roommates_models import RoommateGroup
from apps.bookings.services.booking_service import BookingService
from apps.bookings.services.roommate_group_service import save_roommate_group
from apps.core.exceptions import ConflictError
from apps.profiles.student.models.academic_year import AcademicYear
from apps.profiles.student.models.student_models import Student
from apps.profiles.student.services.academic_year_service import AcademicYearService
from apps.profiles.staff.models.staff_models import Staff


class RoommateGroupTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.floor = make_hierarchy()
        building = cls.floor.building
        year = make_year(building)
        cls.organizer, cls.first, cls.second, cls.replacement, cls.inactive = [
            make_student(number, building.campus, year)
            for number in ("000101", "000102", "TEST103", "TEST104", "TEST105")
        ]
        cls.inactive.user.accountStatus = User.AccountStatus.SUSPENDED
        cls.inactive.user.save(update_fields=["accountStatus"])
        cls.first.user.email = "private-roommate@example.test"
        cls.first.user.save(update_fields=["email"])
        cls.admin = User.objects.create_superuser(
            email="roommate-admin@example.test", password="OnlyTestFixtures!",
        )
        cls.staff = make_staff("GROUPSTAFF", building, Staff.Role.BUILDING_MANAGER)
        cls.no_profile = User.objects.create_student(date_of_birth=date(2003, 1, 1))
        cls.no_profile.is_claimed = True
        cls.no_profile.save(update_fields=["is_claimed"])

    def setUp(self):
        self.list_url = reverse("bookings:student_roommate_group_list")
        self.create_url = reverse("bookings:student_roommate_group_create")
        self.client.force_login(self.organizer.user)

    def edit_url(self, group_pk):
        return reverse("bookings:student_roommate_group_update", args=[group_pk])

    def create_group(self):
        response = self.client.post(self.create_url, {
            "name": "River roommates",
            "roommate_numbers": " 000102, TEST103\n000102 ",
            "organizer": self.first.pk,
        }, follow=True)
        self.assertRedirects(response, self.list_url)
        self.assertContains(response, "Roommate group created.")
        return RoommateGroup.objects.get(organizer=self.organizer)

    def assert_roster(self, group, *students):
        self.assertCountEqual(
            group.memberships.values_list("student__student_id", flat=True),
            [student.student_id for student in students],
        )

    def test_list_create_edit_and_roster_privacy(self):
        empty = self.client.get(self.list_url)
        self.assertContains(empty, "No roommate groups yet")
        self.assertContains(empty, 'aria-current="page"')
        group = self.create_group()
        self.assert_roster(group, self.organizer, self.first, self.second)
        listing = self.client.get(self.list_url)
        self.assertEqual(listing.context["groups"][0].member_count, 3)
        self.assertContains(listing, "River roommates")
        self.assertNotContains(listing, self.first.student_id)

        edit_url = self.edit_url(group.pk)
        page = self.client.get(edit_url)
        self.assertContains(page, 'aria-current="location"')
        self.assertContains(page, self.organizer.student_id)
        self.assertEqual(page.context["form"]["roommate_numbers"].value(), "000102\nTEST103")
        self.assertNotContains(page, self.first.user.email)
        self.assertNotContains(page, self.first.user.date_of_birth.isoformat())
        self.assertNotContains(page, self.first.user.username)
        self.assertNotContains(page, self.replacement.student_id)

        retained_membership = group.memberships.get(student=self.second)
        response = self.client.post(edit_url, {
            "name": "Updated roster",
            "roommate_numbers": "TEST103,TEST104",
        }, follow=True)
        self.assertRedirects(response, self.list_url)
        self.assertContains(response, "Roommate group updated.")
        group.refresh_from_db()
        self.assertEqual(group.name, "Updated roster")
        self.assert_roster(group, self.organizer, self.second, self.replacement)
        self.assertEqual(group.memberships.get(student=self.second), retained_membership)
        self.assertFalse(BookingRequest.objects.exists())
        self.assertFalse(BookingHold.objects.exists())
        self.assertFalse(Assignment.objects.exists())

    def test_invalid_rosters_preserve_input_and_leave_edit_atomic(self):
        group = self.create_group()
        invalid_inputs = {
            " , ": "Enter at least one roommate",
            "000102,THISIS11CHARS": "10 characters or fewer",
            "000102,102": "One or more student numbers could not be added.",
            "000102,test103": "One or more student numbers could not be added.",
            "000102,TEST105": "One or more student numbers could not be added.",
            "000102,000101": "Your own student number is added automatically.",
        }
        for numbers, error in invalid_inputs.items():
            with self.subTest(numbers=numbers):
                response = self.client.post(self.edit_url(group.pk), {
                    "name": "Invalid edit", "roommate_numbers": numbers,
                })
                self.assertContains(response, error, count=1)
                self.assertEqual(response.context["form"]["roommate_numbers"].value(), numbers)
                group.refresh_from_db()
                self.assertEqual(group.name, "River roommates")
                self.assert_roster(group, self.organizer, self.first, self.second)
        invalid_name = self.client.post(self.create_url, {
            "name": " ", "roommate_numbers": "000102",
        })
        self.assertFormError(invalid_name.context["form"], "name", "This field is required.")
        self.assertEqual(RoommateGroup.objects.count(), 1)

    def test_direct_access_is_role_and_organizer_scoped(self):
        group = self.create_group()
        edit_url = self.edit_url(group.pk)
        values = {"name": "Forged roster", "roommate_numbers": "TEST104"}
        self.client.force_login(self.first.user)
        self.assertNotContains(self.client.get(self.list_url), group.name)
        self.assertEqual(self.client.get(edit_url).status_code, 404)
        self.assertEqual(self.client.post(edit_url, values).status_code, 404)
        for invalid_pk in ("bad-id", group.pk + 100):
            url = self.edit_url(invalid_pk)
            self.assertEqual(self.client.get(url).status_code, 404)
            self.assertEqual(self.client.post(url, values).status_code, 404)

        for actor in (self.admin, self.staff, self.no_profile):
            with self.subTest(actor=actor.account_type):
                self.client.force_login(actor)
                for url in (self.list_url, self.create_url, edit_url):
                    self.assertEqual(self.client.get(url).status_code, 403)
                for url in (self.create_url, edit_url):
                    self.assertEqual(self.client.post(url, values).status_code, 403)
                dashboard = self.client.get(reverse("accounts:dashboard"))
                self.assertNotContains(dashboard, self.list_url)

        self.client.force_login(self.inactive.user)
        for url in (self.list_url, self.create_url, edit_url):
            self.assertRedirects(
                self.client.get(url), f"{reverse('accounts:login')}?next={url}",
            )
        group.refresh_from_db()
        self.assertEqual(group.name, "River roommates")
        self.assertEqual(RoommateGroup.objects.count(), 1)

    def test_anonymous_redirect_and_csrf(self):
        self.client.logout()
        for url in (self.list_url, self.create_url, self.edit_url(1)):
            destination = f"{reverse('accounts:login')}?next={url}"
            self.assertRedirects(self.client.get(url), destination)
            if url != self.list_url:
                self.assertRedirects(self.client.post(url), destination)

        client = Client(enforce_csrf_checks=True)
        client.force_login(self.organizer.user)
        data = {"name": "CSRF test", "roommate_numbers": "000102"}
        self.assertEqual(client.post(self.create_url, data).status_code, 403)
        self.assertFalse(RoommateGroup.objects.exists())
        self.assertContains(client.get(self.create_url), 'name="csrfmiddlewaretoken"')
        data["csrfmiddlewaretoken"] = client.cookies["csrftoken"].value
        self.assertRedirects(client.post(self.create_url, data), self.list_url)
        self.assertEqual(client.post(self.edit_url(RoommateGroup.objects.get().pk)).status_code, 403)

    def test_booking_submission_snapshots_roster_and_edit_preserves_consent(self):
        self.assertEqual(connection.vendor, "postgresql")
        group = self.create_group()
        triple = BedConfiguration.objects.create(name="Triple", bed_count=3)
        room = RoomService.create_room(actor=self.admin, floor=self.floor, bed_configuration_override=triple)
        building = self.floor.building
        from apps.profiles.student.services.building_placement_service import BuildingPlacementService
        for student in (self.organizer, self.first, self.second):
            BuildingPlacementService.authorize(
                actor=self.admin, student=student, building=building,
                start_date=student.campus_assignments.get().start_date, reason="Group housing placement",
            )
        now = timezone.now()
        period = BookingPeriod.objects.create(
            building=building, name="Fictional booking period",
            opens_at=now - timedelta(days=1), closes_at=now + timedelta(days=2),
        )
        roster = [self.organizer.pk, self.first.pk, self.second.pk]
        booking = BookingService.submit_group(
            expected_student_ids=roster,
            beds_by_student=dict(zip(roster, room.beds.order_by("position").values_list("pk", flat=True))),
            actor=self.organizer.user, group_id=group.pk, room_id=room.pk,
            period_id=period.pk, planned_check_in=timezone.localdate(
                now, timezone=ZoneInfo(building.campus.timezone),
            ),
        )
        consent = BookingParticipant.ConsentStatus
        self.assertEqual(dict(booking.participants.values_list("student_id", "consent_status")), {
            self.organizer.pk: consent.ACCEPTED,
            self.first.pk: consent.PENDING,
            self.second.pk: consent.PENDING,
        })
        BookingService.respond_to_group_invitation(
            actor=self.first.user, booking_id=booking.pk, accept=True,
        )
        snapshot = list(booking.participants.order_by("pk").values())
        booking_state = BookingRequest.objects.values().get(pk=booking.pk)
        edit_url = self.edit_url(group.pk)
        self.assertContains(self.client.get(edit_url), "Roster changes apply to future booking submissions.")
        self.assertRedirects(self.client.post(edit_url, {
            "name": "Future roster", "roommate_numbers": "TEST103,TEST104",
        }), self.list_url)
        self.assert_roster(group, self.organizer, self.second, self.replacement)
        self.assertEqual(list(booking.participants.order_by("pk").values()), snapshot)
        self.assertEqual(BookingRequest.objects.values().get(pk=booking.pk), booking_state)
        self.assertFalse(BookingHold.objects.exists())
        self.assertFalse(Assignment.objects.exists())


class BookingFixtures:
    @classmethod
    def set_up_booking_data(cls):
        cls.floor = make_hierarchy()
        cls.building = cls.floor.building
        cls.campus = cls.building.campus
        cls.admin = User.objects.create_superuser(email="booking@example.test", password="FixturesOnly!")
        cls.manager = make_staff("BOOKMGR", cls.building, Staff.Role.BUILDING_MANAGER)
        cls.staff = make_staff("BOOKSTAFF", cls.building, Staff.Role.BUILDING_STAFF)
        cls.room = RoomService.create_room(actor=cls.admin, floor=cls.floor)
        year = make_year(cls.building)
        cls.day = year.start_date + timedelta(days=9)
        cls.organizer = make_student("TEST201", cls.campus, year, start_date=cls.day, building=cls.building, actor=cls.admin)
        cls.invitee = make_student("TEST202", cls.campus, year, building=cls.building, actor=cls.admin)
        cls.competitor = make_student("TEST203", cls.campus, year, building=cls.building, actor=cls.admin)
        cls.group = save_roommate_group(
            actor=cls.organizer.user, name="Booking roster",
            roommate_numbers={cls.invitee.student_id},
        )
        now = timezone.now()
        cls.period = BookingPeriod.objects.create(
            building=cls.building, name="Allocation intake",
            opens_at=now - timedelta(days=1), closes_at=now + timedelta(days=1),
        )

    def data(self, **overrides):
        return {
            "room_id": self.room.pk,
            "period_id": self.period.pk,
            "planned_check_in": self.day.isoformat(),
            f"bed_{self.organizer.pk}": self.room.beds.get(position=2).pk,
            **overrides,
        }

    def schedule(self):
        return {"check_in_deadline": self.day.isoformat(), "grace_period_days": 1}

    def reviewed_schedule(self, booking, **overrides):
        url = self.staff_url("approve", booking)
        response = self.client.get(url)
        values = {**self.schedule(), **overrides, "review_token": response.context["form"]["review_token"].value()}
        review = self.client.post(url, values)
        return {**values, "schedule_review": review.context["schedule_review"]}

    def staff_url(self, action, booking=None):
        args = [self.building.pk]
        if booking:
            args.append(booking.pk)
        return reverse(f"bookings:staff_booking_{action}", args=args)

    def student_url(self, action, booking=None):
        return reverse(f"bookings:student_booking_{action}", args=[booking.pk] if booking else [])

    def set_strategy(self, strategy):
        self.building.allocation_strategy = strategy
        self.building.save(update_fields=["allocation_strategy"])

    def submit(self, student=None, *, group=False, room=None):
        actor = student or self.organizer
        room = room or self.room
        beds = list(room.beds.order_by("position").values_list("pk", flat=True))
        values = {
            "actor": actor.user,
            "room_id": room.pk,
            "period_id": self.period.pk,
            "planned_check_in": self.day,
        }
        if group:
            roster = [self.organizer.pk, self.invitee.pk]
            return BookingService.submit_group(
                group_id=self.group.pk, expected_student_ids=roster,
                beds_by_student=dict(zip(roster, reversed(beds))), **values,
            )
        return BookingService.submit_solo(bed_id=beds[-1], **values)

    def legacy_approval(self, booking, strategy):
        booking.participants.update(selected_bed=None)
        BookingRequest.objects.filter(pk=booking.pk).update(
            status=BookingRequest.Status.APPROVED, decided_by=self.manager, decided_at=timezone.now(),
        )
        allocation = AllocationRequest.objects.create(
            request_type="GROUP" if booking.roommate_group_id else "INDIVIDUAL",
            source=AllocationRequest.Source.BOOKING, booking_request=booking,
            allocation_strategy=strategy, building=self.building,
            expected_check_in=self.day, check_in_deadline=self.day,
            requested_by=self.manager,
        )
        members = [allocation.members.create(student=hold.participant.student) for hold in self.holds(booking)]
        if booking.roommate_group_id:
            from apps.assignments.services.allocation_service import _write_proposals
            _write_proposals(allocation, members, {hold.participant.student_id: hold.bed for hold in self.holds(booking)})
        return allocation

    def review_group(self, url, data, roommate=None):
        roommate = roommate or self.invitee
        data.update({f"bed_{roommate.pk}": self.room.beds.get(position=1).pk})
        review = self.client.post(url, {**data, "review_selection": "1"})
        self.assertContains(review, "Confirm and invite roommates")
        data["selection_token"] = review.context["selection_token"]

    def accept(self, booking):
        return BookingService.respond_to_group_invitation(
            actor=self.invitee.user, booking_id=booking.pk, accept=True,
        )

    def holds(self, booking):
        return BookingHold.objects.filter(participant__booking=booking, closed_at__isnull=True)


class BookingWorkflowTests(BookingFixtures, TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.set_up_booking_data()

    def setUp(self):
        self.client.force_login(self.organizer.user)

    def test_staff_building_picker_preserves_unicode_names_and_separators(self):
        self.campus.name = "明德校区"
        self.campus.save(update_fields=["name"])
        self.campus.refresh_from_db()
        self.assertEqual(self.campus.name, "明德校区")

        self.client.force_login(self.admin)
        response = self.client.get(reverse("bookings:staff_booking_entry"))
        label = f"{self.building.name} · 明德校区 · {self.building.building_number}"
        self.assertContains(response, label)
        self.assertNotContains(response, "Â·")

    def test_ticket_uses_canonical_permission_scope_and_is_private(self):
        booking = self.submit()
        headers = {"X-Record-Drawer": "booking"}
        student_url = self.student_url("detail", booking)
        staff_url = self.staff_url("detail", booking)
        original = BookingRequest.objects.values().get(pk=booking.pk)
        self.assertContains(self.client.get(student_url), "Booking details")
        student_ticket = self.client.get(student_url, headers=headers)
        self.assertContains(student_ticket, "data-booking-ticket")
        self.assertContains(student_ticket, "Withdraw booking")
        self.assertNotContains(student_ticket, "Approve booking")
        self.assertIn("no-store", student_ticket.headers["Cache-Control"])
        self.assertIn("X-Record-Drawer", student_ticket.headers["Vary"])
        self.client.force_login(self.competitor.user)
        self.assertNotContains(self.client.get(student_url, headers=headers), self.organizer.full_name, status_code=404)
        for actor in (self.admin, self.manager, self.staff):
            with self.subTest(actor=actor.pk):
                self.client.force_login(actor)
                self.assertContains(self.client.get(staff_url, headers=headers), "data-booking-ticket")
        self.assertEqual(BookingRequest.objects.values().get(pk=booking.pk), original)

    def test_solo_discovery_submission_and_reservation_navigation(self):
        placement = self.organizer.campus_assignments.get()
        placement.academic_year = None
        placement.save(update_fields=["academic_year"])
        self.assertIsNone(self.organizer.current_enrollment)
        self.set_strategy(Building.AllocationStrategy.AUTOMATIC)
        url = self.student_url("create")
        page = self.client.get(url, self.data())
        self.assertContains(page, "Choose beds")
        self.assertContains(page, self.room.full_code)
        self.assertEqual(page.context["selected_room"].uncommitted_beds, 2)
        self.assertContains(page, self.period.name)
        preview = self.client.post(url, self.data(review_selection="1"))
        self.assertContains(preview, "Bed 2")
        self.assertContains(preview, "UTC+8")
        self.assertFalse(BookingHold.objects.exists())
        self.assertFalse(BookingRequest.objects.exists())
        response = self.client.post(url, self.data(selection_token=preview.context["selection_token"]))
        booking = BookingRequest.objects.get()
        self.assertRedirects(response, self.student_url("detail", booking))
        self.assertEqual(self.holds(booking).get().bed.position, 2)
        self.assertFalse(Assignment.objects.exists())

        self.client.force_login(self.manager)
        self.assertContains(self.client.get(self.staff_url("queue")), self.organizer.full_name)
        approve = self.staff_url("approve", booking)
        self.assertContains(self.client.get(approve), "Check-in deadline")
        self.assertRedirects(self.client.post(approve, self.reviewed_schedule(booking)), self.staff_url("detail", booking))
        booking.refresh_from_db()
        self.assertIsNotNone(booking.closed_at)
        self.assertFalse(self.holds(booking).exists())

        self.client.force_login(self.organizer.user)
        detail = self.client.get(self.student_url("detail", booking))
        reservation = Assignment.objects.get(student=self.organizer)
        self.assertContains(detail, reverse("assignments:assignment-detail", args=[reservation.pk]))
        self.assertContains(detail, "My accommodation")
        self.assertContains(detail, "Awaiting physical check-in.")
        self.assertNotContains(detail, "Physical check-in recorded")
        slip = reverse("assignments:assignment-slip", args=[reservation.pk])
        self.assertContains(detail, slip)
        self.assertEqual(self.client.get(slip).status_code, 200)
        self.assertNotContains(detail, "Withdraw booking")
        self.assertContains(self.client.get(self.student_url("list"), {"section": "history"}), self.room.full_code)
        self.client.force_login(self.competitor.user)
        self.assertEqual(self.client.get(slip).status_code, 404)

    def test_solo_review_preserves_exact_choice_and_rejects_changes(self):
        url = self.student_url("create")
        self.assertContains(self.client.post(url, self.data()), "Review the current bed selection")
        preview = self.client.post(url, self.data(review_selection="1"))
        token = preview.context["selection_token"]
        edit = self.client.post(url, self.data(edit_selection="1", selection_token=token))
        field = f"bed_{self.organizer.pk}"
        self.assertEqual(edit.context["form"][field].value(), str(self.data()[field]))
        forged = self.data(selection_token=token)
        forged[field] = self.room.beds.get(position=1).pk
        self.assertContains(self.client.post(url, forged), "Review the current bed selection")
        self.assertFalse(BookingRequest.objects.exists())
        self.assertFalse(BookingHold.objects.exists())

    def test_drawer_approval_revalidates_snapshot_and_preserves_queue(self):
        booking = self.submit()
        self.client.force_login(self.manager)
        approve = self.staff_url("approve", booking)
        drawer = self.client.get(self.staff_url("detail", booking), HTTP_X_RECORD_DRAWER="booking")
        self.assertContains(drawer, "Review schedule")
        self.assertContains(drawer, "<strong>Bed 2</strong> held")
        token = drawer.context["approval_form"]["review_token"].value()
        queue = self.staff_url("queue") + "?section=review&kind=individual&q=TEST201&page=1"
        values = {"review_token": token, "queue_return": queue}
        header = {"HTTP_X_RECORD_DRAWER": "booking-decision"}
        invalid = self.client.post(approve, values, **header)
        self.assertContains(invalid, "This field is required.", status_code=422)

        new_bed = self.room.beds.get(position=1)
        booking.participants.update(selected_bed=new_bed)
        self.holds(booking).update(bed=new_bed)
        values.update(self.schedule())
        stale = self.client.post(approve, values, **header)
        self.assertContains(stale, "The held beds changed", status_code=422)
        self.assertFalse(Assignment.objects.exists())
        self.assertEqual(self.holds(booking).count(), 1)

        fresh = self.client.get(self.staff_url("detail", booking), HTTP_X_RECORD_DRAWER="booking")
        values["review_token"] = fresh.context["approval_form"]["review_token"].value()
        review = self.client.post(approve, values, **header)
        self.assertContains(review, "Last permitted check-in day", status_code=202)
        values["schedule_review"] = review.context["schedule_review"]
        self.assertEqual(self.client.post(approve, values, **header).json()["location"], queue)
        self.assertFalse(self.client.get(queue).context["bookings"])
        assignment = Assignment.objects.get()
        self.assertEqual(assignment.bed, new_bed)
        self.assertEqual(assignment.status, Assignment.Status.RESERVED)
        self.assertFalse(self.holds(booking).exists())
        self.assertEqual(self.client.post(approve, values, **header).status_code, 404)

    def test_inline_rejection_releases_hold_and_rejects_external_return(self):
        booking = self.submit()
        self.client.force_login(self.staff)
        detail = self.staff_url("detail", booking)
        reject = self.staff_url("reject", booking)
        self.assertNotContains(self.client.get(detail, HTTP_X_RECORD_DRAWER="booking"), "Confirm rejection")
        self.assertEqual(self.client.post(reject, HTTP_X_RECORD_DRAWER="booking-decision").status_code, 403)
        self.client.force_login(self.manager)
        self.assertContains(self.client.get(detail, HTTP_X_RECORD_DRAWER="booking"), "Confirm rejection")
        response = self.client.post(
            reject, {"queue_return": "https://outside.example/"}, HTTP_X_RECORD_DRAWER="booking-decision",
        )
        self.assertEqual(response.json()["location"], detail)
        booking.refresh_from_db()
        self.assertEqual(booking.status, BookingRequest.Status.REJECTED)
        self.assertFalse(self.holds(booking).exists())
        self.assertFalse(Assignment.objects.exists())

    def test_expired_invitation_has_no_active_response_action(self):
        booking = self.submit(group=True)
        BookingRequest.objects.filter(pk=booking.pk).update(expires_at=timezone.now())
        self.client.force_login(self.invitee.user)
        invitation = self.student_url("invitation", booking)
        detail = self.student_url("detail", booking)
        self.assertRedirects(self.client.get(invitation), detail)
        self.assertNotContains(self.client.get(detail), invitation)
        directory = self.client.get(self.student_url("list"), {"section": "invitations"})
        self.assertNotContains(directory, invitation)
        self.assertRedirects(self.client.post(invitation, {"response": "accept"}), detail)
        booking.refresh_from_db()
        self.assertEqual(booking.status, BookingRequest.Status.EXPIRED)
        self.assertFalse(self.holds(booking).exists())

    def test_open_placement_and_period_can_cross_academic_year_rollover(self):
        intake_year = self.organizer.campus_assignments.get().academic_year
        arrival = intake_year.end_date + timedelta(days=1)
        next_year = AcademicYear.objects.create(
            name="Next intake year", start_date=arrival, end_date=arrival + timedelta(days=365),
        )
        self.period.academic_year = intake_year
        self.period.closes_at = datetime.combine(
            arrival + timedelta(days=2), time.min, ZoneInfo(self.campus.timezone),
        )
        self.period.save(update_fields=["academic_year", "closes_at"])
        AcademicYearService.set_current(actor=self.admin, academic_year=next_year)

        url = self.student_url("create")
        data = self.data(planned_check_in=arrival.isoformat())
        review = self.client.post(url, {**data, "review_selection": "1"})
        response = self.client.post(url, {**data, "selection_token": review.context["selection_token"]})
        self.assertEqual(response.status_code, 302)
        booking = BookingRequest.objects.get()
        self.assertEqual(booking.planned_check_in, arrival)
        self.assertEqual(booking.period.academic_year, intake_year)

    def test_discovery_cards_cover_all_matching_rooms_and_scope_building_ids(self):
        self.floor.max_rooms_per_floor = 24
        self.floor.save(update_fields=["max_rooms_per_floor"])
        for _ in range(21):
            RoomService.create_room(actor=self.admin, floor=self.floor)
        self.submit(student=self.competitor)
        foreign_campus = Campus.objects.create(
            university=self.campus.university, name="Separate Campus", code="SEPARATE",
            country="CN", timezone="Asia/Shanghai",
        )
        foreign_building = Building.objects.create(
            campus=foreign_campus, name=self.building.name, code="OTHER",
            building_number=self.building.building_number, max_floors=2,
            default_bed_configuration=self.building.default_bed_configuration,
        )
        url = self.student_url("create")
        self.assertContains(self.client.get(url), "A future building designation is recorded")
        params = {"planned_check_in": self.day.isoformat(), "building": self.building.name}
        browse = self.client.get(url, {**params, "stage": "discover"})
        self.assertContains(browse, "43 available")
        self.assertNotContains(browse, foreign_campus.name)
        self.assertNotContains(browse, self.competitor.full_name)
        self.assertEqual(len(browse.context["page_obj"].object_list), 1)
        card = browse.context["page_obj"].object_list[0]
        self.assertEqual((card.available_places, card.operational_places, card.compatible_rooms), (43, 44, 22))
        group = self.client.get(reverse("bookings:student_group_booking_create"), {
            **params, "stage": "discover", "group_id": self.group.pk,
        })
        self.assertContains(group, "42 available")
        self.assertContains(group, f"group_id={self.group.pk}")
        result = self.client.get(url, {**params, "building_id": self.building.pk, "page": 2})
        self.assertEqual(len(result.context["room_cards"]), 2)
        forged = self.client.get(url, {**params, "building_id": foreign_building.pk, "room_id": self.room.pk})
        self.assertContains(forged, "That building no longer matches")
        self.assertIsNone(forged.context["selected_room"])

    def test_staff_queue_filters_preserve_snapshot_counts_and_building_scope(self):
        group_booking = self.submit(group=True)
        self.client.force_login(self.manager)
        queue = self.staff_url("queue")
        params = {"section": "consent", "kind": "group", "period": self.period.pk}
        result = self.client.get(queue, {**params, "q": self.organizer.student_id})
        self.assertContains(result, "1 of 2 accepted")
        self.assertEqual(list(result.context["bookings"]), [group_booking])
        self.assertFalse(self.client.get(queue, {**params, "q": self.invitee.student_id}).context["bookings"])
        self.assertFalse(self.client.get(queue, {**params, "kind": "individual"}).context["bookings"])
        self.assertFalse(self.client.get(queue, {**params, "section": "history"}).context["bookings"])

    def test_discovery_and_submission_restrict_dated_inventory_and_forged_fields(self):
        url = self.student_url("create")
        for data in (
            self.data(planned_check_in=(self.day - timedelta(days=1)).isoformat()),
            self.data(room_id="invalid"),
            self.data(period_id="invalid"),
        ):
            with self.subTest(data=data):
                self.assertEqual(self.client.post(url, data).status_code, 200)
                self.assertFalse(BookingRequest.objects.exists())

        other_campus = Campus.objects.create(
            university=self.campus.university, name="Unrelated Campus", code="OTHER",
            country="CN", timezone="Asia/Shanghai",
        )
        other_building = Building.objects.create(
            campus=other_campus, building_number="30", name="Cedar Hall", code="CEDAR",
            student_population=self.building.student_population,
            gender_policy=self.building.gender_policy,
            default_bed_configuration=self.building.default_bed_configuration,
            max_floors=2,
        )
        other_floor = Floor.objects.create(building=other_building, floor_number=1, max_rooms_per_floor=2)
        other_room = RoomService.create_room(actor=self.admin, floor=other_floor)
        other_period = BookingPeriod.objects.create(
            building=other_building, name="Foreign window",
            opens_at=self.period.opens_at, closes_at=self.period.closes_at,
        )
        self.assertNotContains(self.client.get(url, self.data()), other_building.name)
        self.assertEqual(self.client.post(url, self.data(room_id=other_room.pk, period_id=other_period.pk)).status_code, 200)
        self.assertEqual(self.client.post(url, self.data(period_id=other_period.pk)).status_code, 200)
        self.assertFalse(BookingRequest.objects.exists())

        for record, field, value in (
            (self.building, "student_population", Building.StudentPopulation.CHINESE),
            (self.building, "gender_policy", Building.GenderPolicy.FEMALE_ONLY),
            (self.floor, "gender_configuration", Floor.GenderConfiguration.FEMALE),
            (self.floor, "is_restricted", True),
            (self.period, "closes_at", timezone.now()),
        ):
            with self.subTest(field=field):
                model = type(record)
                old = getattr(record, field)
                model.objects.filter(pk=record.pk).update(**{field: value})
                self.assertContains(self.client.get(url, self.data()), "No compatible rooms")
                self.assertEqual(self.client.post(url, self.data()).status_code, 200)
                self.assertFalse(BookingRequest.objects.exists())
                model.objects.filter(pk=record.pk).update(**{field: old})

        self.room.beds.update(status=Bed.Status.MAINTENANCE)
        self.assertContains(self.client.post(url, self.data()), "The selected room is unavailable")

    def test_access_scope_and_csrf(self):
        no_profile = User.objects.create_student(date_of_birth=date(2003, 1, 1))
        no_profile.is_claimed = True
        no_profile.save(update_fields=["is_claimed"])
        url = self.student_url("create")
        anonymous = Client()
        self.assertRedirects(anonymous.get(url), f"{reverse('accounts:login')}?next={url}")
        for actor in (no_profile, self.staff):
            self.client.force_login(actor)
            self.assertEqual(self.client.get(url).status_code, 403)
            self.assertEqual(self.client.post(url, self.data()).status_code, 403)
        booking = self.submit()
        self.client.force_login(self.invitee.user)
        for action in ("detail", "withdraw", "invitation"):
            endpoint = self.student_url(action, booking)
            self.assertEqual(self.client.get(endpoint).status_code, 404)
            if action != "detail":
                self.assertEqual(self.client.post(endpoint).status_code, 404)

        self.assertEqual(self.client.get(self.staff_url("queue")).status_code, 404)
        self.client.force_login(self.staff)
        for action in ("approve", "reject"):
            endpoint = self.staff_url(action, booking)
            self.assertEqual(self.client.get(endpoint).status_code, 403)
            self.assertEqual(self.client.post(endpoint, self.schedule()).status_code, 403)
        self.assertEqual(self.client.get(reverse("bookings:staff_booking_detail", args=[self.building.pk, "bad"])).status_code, 404)
        self.assertEqual(self.client.get(reverse("bookings:staff_booking_queue", args=["bad"])).status_code, 404)
        foreign = Building.objects.create(
            campus=self.campus, building_number="12", name="Foreign Hall", code="FOREIGN",
            student_population=self.building.student_population,
            gender_policy=self.building.gender_policy,
            default_bed_configuration=self.building.default_bed_configuration,
            max_floors=2,
        )
        self.assertEqual(self.client.get(reverse("bookings:staff_booking_queue", args=[foreign.pk])).status_code, 404)
        foreign_detail = reverse("bookings:staff_booking_approve", args=[foreign.pk, booking.pk])
        self.assertEqual(self.client.get(foreign_detail).status_code, 404)
        self.assertEqual(self.client.post(foreign_detail, self.schedule()).status_code, 404)

        secured = Client(enforce_csrf_checks=True)
        secured.force_login(self.organizer.user)
        self.assertContains(secured.get(url, self.data()), "csrfmiddlewaretoken")
        self.assertEqual(secured.post(url, self.data()).status_code, 403)
        self.assertEqual(BookingRequest.objects.count(), 1)

    def test_group_http_consent_capacity_and_decline(self):
        url = reverse("bookings:student_group_booking_create")
        group_data = self.data(group_id=self.group.pk)
        review = self.client.get(url, group_data)
        self.assertContains(review, self.invitee.student_id)
        group_data["reviewed_roster"] = review.context["reviewed_roster"]
        self.assertEqual(self.client.post(url, {**group_data, "reviewed_roster": "invalid"}).status_code, 200)
        self.assertFalse(BookingRequest.objects.exists())
        self.review_group(url, group_data)
        self.assertEqual(self.client.post(url, group_data).status_code, 302)
        booking = BookingRequest.objects.get()
        self.assertFalse(self.holds(booking).exists())
        invitation = self.student_url("invitation", booking)
        withdraw = self.student_url("withdraw", booking)
        self.assertEqual(self.client.get(invitation).status_code, 404)
        self.client.force_login(self.competitor.user)
        self.assertEqual(self.client.post(invitation, {"response": "accept"}).status_code, 404)

        competing_booking = self.submit(self.competitor)
        self.client.force_login(self.invitee.user)
        self.assertContains(self.client.get(self.student_url("list"), {"section": "invitations"}), "response pending")
        self.assertContains(self.client.get(invitation), "Declining closes")
        self.assertContains(self.client.get(invitation), 'name="response" value="accept"')
        self.assertContains(self.client.get(invitation), 'name="response" value="decline"')
        self.assertEqual(self.client.post(withdraw).status_code, 404)
        self.assertContains(self.client.get(invitation), "Bed 1")
        self.assertRedirects(self.client.post(invitation, {"response": "accept"}), self.student_url("detail", booking))
        booking.refresh_from_db()
        self.assertEqual(booking.status, BookingRequest.Status.INVALIDATED)
        self.assertFalse(self.holds(booking).exists())
        self.assertEqual(
            booking.participants.get(student=self.invitee).consent_status,
            BookingParticipant.ConsentStatus.PENDING,
        )
        BookingService.withdraw_solo(actor=self.competitor.user, booking_id=competing_booking.pk)
        booking = self.submit(group=True)
        invitation = self.student_url("invitation", booking)
        self.assertRedirects(self.client.post(invitation, {"response": "accept"}), self.student_url("detail", booking))
        self.assertEqual(self.holds(booking).values("bed_id").distinct().count(), 2)
        self.assertEqual(self.client.post(invitation, {"response": "accept"}).status_code, 404)

        BookingService.withdraw_solo(actor=self.organizer.user, booking_id=booking.pk)
        self.assertFalse(self.holds(booking).exists())
        second = self.submit(group=True)
        self.assertEqual(self.client.post(self.student_url("invitation", second), {"response": "decline"}).status_code, 302)
        second.refresh_from_db()
        self.assertEqual(second.status, BookingRequest.Status.CANCELLED)

    def test_group_mapping_requires_distinct_beds_and_signed_confirmation(self):
        url = reverse("bookings:student_group_booking_create")
        data = self.data(group_id=self.group.pk)
        review = self.client.get(url, data)
        data["reviewed_roster"] = review.context["reviewed_roster"]
        data[f"bed_{self.invitee.pk}"] = data[f"bed_{self.organizer.pk}"]
        self.assertContains(self.client.post(url, {**data, "review_selection": "1"}), "distinct bed")
        self.review_group(url, data)
        self.assertContains(
            self.client.post(url, {**data, "selection_token": "forged"}),
            "Review the current bed selection",
        )
        self.assertFalse(BookingRequest.objects.exists())
        self.assertFalse(BookingHold.objects.exists())

    def test_group_submission_requires_review_of_changed_roster(self):
        url = reverse("bookings:student_group_booking_create")
        data = self.data(group_id=self.group.pk)
        review = self.client.get(url, data)
        data["reviewed_roster"] = review.context["reviewed_roster"]
        save_roommate_group(
            actor=self.organizer.user, group_id=self.group.pk, name=self.group.name,
            roommate_numbers={self.competitor.student_id},
        )
        result = self.client.post(url, data)
        self.assertContains(result, "The roommate roster changed")
        self.assertContains(result, "Review current roster again")
        self.assertNotContains(result, "Submit and invite roommates")
        self.assertFalse(BookingRequest.objects.exists())
        self.assertFalse(BookingHold.objects.exists())
        self.assertIsNone(result.context["reviewed_roster"])
        rereview = self.client.get(url, self.data(group_id=self.group.pk))
        data["reviewed_roster"] = rereview.context["reviewed_roster"]
        self.review_group(url, data, self.competitor)
        self.assertEqual(self.client.post(url, data).status_code, 302)
        self.assertCountEqual(
            BookingParticipant.objects.values_list("student_id", flat=True),
            [self.organizer.pk, self.competitor.pk],
        )

    def test_group_automatic_consumes_holds_once(self):
        self.set_strategy(Building.AllocationStrategy.AUTOMATIC)
        booking = self.submit(group=True)
        self.accept(booking)
        Campus.objects.filter(pk=self.building.campus_id).update(default_check_in_grace_period_days=3)
        self.client.force_login(self.manager)
        url = self.staff_url("approve", booking)
        self.assertEqual(self.client.post(url, self.reviewed_schedule(booking, grace_period_days="")).status_code, 302)
        self.assertEqual(self.client.post(url, self.schedule()).status_code, 404)
        self.assertEqual(Assignment.objects.count(), 2)
        self.assertEqual(set(Assignment.objects.values_list("grace_period_days", flat=True)), {3})
        self.assertEqual(
            BookingHold.objects.filter(closure_reason=BookingHold.ClosureReason.CONSUMED).count(), 2,
        )

    def test_booking_default_change_requires_another_review_and_zero_is_an_override(self):
        booking = self.submit()
        self.client.force_login(self.manager)
        Campus.objects.filter(pk=self.building.campus_id).update(default_check_in_grace_period_days=3)
        url = self.staff_url("approve", booking)
        values = self.reviewed_schedule(booking, grace_period_days="")
        Campus.objects.filter(pk=self.building.campus_id).update(default_check_in_grace_period_days=5)
        self.assertContains(self.client.post(url, values), "campus default changed")
        self.assertFalse(Assignment.objects.exists())
        self.assertEqual(self.holds(booking).count(), 1)
        values = self.reviewed_schedule(booking, grace_period_days=0)
        Campus.objects.filter(pk=self.building.campus_id).update(default_check_in_grace_period_days=6)
        self.assertEqual(self.client.post(url, values).status_code, 302)
        self.assertEqual(Assignment.objects.get().grace_period_days, 0)

    def verify_deferred_group(self, strategy):
        self.set_strategy(strategy)
        booking = self.submit(group=True)
        self.accept(booking)
        allocation = self.legacy_approval(booking, strategy)
        self.assertEqual(allocation.allocation_strategy, strategy)
        self.assertEqual(self.holds(booking).count(), 2)
        self.assertFalse(Assignment.objects.exists())
        self.set_strategy(Building.AllocationStrategy.AUTOMATIC)
        with self.assertRaises(ConflictError):
            AllocationService.execute_automatic_allocation(
                actor=self.admin, student=self.competitor, building=self.building,
                expected_check_in=self.day, check_in_deadline=self.day,
            )
        with self.assertRaises(ConflictError):
            self.submit(self.competitor)

        confirm = self.staff_url("confirm_group", booking)
        self.client.force_login(self.staff)
        self.assertEqual(self.client.get(confirm).status_code, 403)
        self.assertEqual(self.client.post(confirm).status_code, 403)
        self.client.force_login(self.manager)
        for wrong in ("prepare", "confirm"):
            self.assertEqual(self.client.get(self.staff_url(wrong, booking)).status_code, 404)
            self.assertEqual(self.client.post(self.staff_url(wrong, booking)).status_code, 404)
        self.assertContains(self.client.post(confirm, {"reviewed_proposal": "tampered"}), "review the proposal again")
        review = self.client.get(confirm)
        self.assertContains(review, self.invitee.full_name)
        token = review.context["form"]["reviewed_proposal"].value()
        members = list(allocation.members.order_by("pk"))
        first, second = members
        first.assigned_bed_id, second.assigned_bed_id = second.assigned_bed_id, first.assigned_bed_id
        stale = GroupBookingAllocationConfirmationForm.sign_proposal(booking_id=booking.pk, members=members)
        self.assertContains(self.client.post(confirm, {"reviewed_proposal": stale}), "proposal")
        self.assertEqual(self.holds(booking).count(), 2)
        self.assertFalse(Assignment.objects.exists())
        self.assertEqual(self.client.post(confirm, {"reviewed_proposal": token}).status_code, 302)
        self.assertEqual(self.client.post(confirm, {"reviewed_proposal": token}).status_code, 404)
        self.assertEqual(Assignment.objects.count(), 2)
        self.assertFalse(self.holds(booking).exists())
        self.assertEqual(BookingHold.objects.filter(closure_reason=BookingHold.ClosureReason.CONSUMED).count(), 2)
        self.client.force_login(self.invitee.user)
        detail = self.client.get(self.student_url("detail", booking))
        for assignment in Assignment.objects.all():
            link = reverse("assignments:assignment-detail", args=[assignment.pk])
            if assignment.student_id == self.invitee.pk:
                self.assertContains(detail, link)
            else:
                self.assertNotContains(detail, link)

    def test_group_recommended_retains_capacity_until_confirmation(self):
        self.verify_deferred_group(Building.AllocationStrategy.RECOMMENDED)

    def test_group_manual_retains_capacity_until_confirmation(self):
        self.verify_deferred_group(Building.AllocationStrategy.MANUAL)

    def verify_deferred_solo(self, strategy):
        self.set_strategy(strategy)
        booking = self.submit()
        self.legacy_approval(booking, strategy)
        self.client.force_login(self.manager)
        self.assertEqual(self.holds(booking).count(), 1)
        self.assertFalse(Assignment.objects.exists())

        prepare = self.staff_url("prepare", booking)
        confirm = self.staff_url("confirm", booking)
        self.assertEqual(self.client.get(confirm).status_code, 404)
        held = self.holds(booking).get().bed_id
        other = self.room.beds.exclude(pk=held).get().pk
        self.client.force_login(self.staff)
        self.assertEqual(self.client.get(prepare).status_code, 403)
        self.client.force_login(self.manager)
        self.assertEqual(self.client.get(prepare).status_code, 200)
        if strategy == Building.AllocationStrategy.MANUAL:
            self.assertEqual(self.client.post(prepare, {"selected_bed_id": other}).status_code, 200)
        self.assertEqual(self.client.post(prepare, {"selected_bed_id": held}).status_code, 302)
        self.client.force_login(self.staff)
        self.assertEqual(self.client.get(confirm).status_code, 403)
        self.assertEqual(self.client.post(confirm, {"expected_bed_id": held}).status_code, 403)

        self.client.force_login(self.manager)
        self.assertEqual(self.client.get(self.staff_url("confirm_group", booking)).status_code, 404)
        self.assertContains(self.client.post(confirm, {"expected_bed_id": other}), "proposal")
        review = self.client.get(confirm)
        self.assertEqual(review.context["form"]["expected_bed_id"].value(), held)
        self.assertEqual(self.client.post(confirm, {"expected_bed_id": held}).status_code, 302)
        self.assertEqual(Assignment.objects.get(student=self.organizer).bed_id, held)
        self.assertFalse(self.holds(booking).exists())

    def test_legacy_solo_recommended_reconciled_by_manager(self):
        self.verify_deferred_solo(Building.AllocationStrategy.RECOMMENDED)

    def test_legacy_solo_manual_reconciled_by_manager(self):
        self.verify_deferred_solo(Building.AllocationStrategy.MANUAL)

    def test_period_local_time_scope_and_window_boundaries(self):
        url = self.staff_url("period_create")
        opens = timezone.localtime(self.period.opens_at, ZoneInfo(self.campus.timezone))
        closes = opens + timedelta(days=3)
        values = {
            "academic_year": self.organizer.campus_assignments.get().academic_year_id,
            "name": "New intake", "opens_at": opens.strftime("%Y-%m-%dT%H:%M:%S"),
            "closes_at": closes.strftime("%Y-%m-%dT%H:%M:%S"),
        }
        self.client.force_login(self.staff)
        self.assertContains(self.client.get(self.staff_url("period_list")), self.period.name)
        self.assertEqual(self.client.get(url).status_code, 403)
        self.assertEqual(self.client.post(url, values).status_code, 403)
        self.client.force_login(self.manager)
        self.assertContains(self.client.get(url), "Asia/Shanghai (UTC+8)")
        unclassified = {key: value for key, value in values.items() if key != "academic_year"}
        self.assertTrue(self.client.post(url, unclassified).context["form"].errors["academic_year"])
        Campus.objects.filter(pk=self.campus.pk).update(timezone="America/New_York")
        ambiguous = {**values, "opens_at": "2026-11-01T01:30", "closes_at": "2026-11-02T12:00"}
        response = self.client.post(url, ambiguous)
        self.assertTrue(response.context["form"].errors["opens_at"])
        Campus.objects.filter(pk=self.campus.pk).update(timezone=self.campus.timezone)
        self.assertFalse(BookingPeriod.objects.filter(name=values["name"]).exists())
        self.assertRedirects(self.client.post(url, values), self.staff_url("period_list"))
        period = BookingPeriod.objects.get(name="New intake")
        self.assertEqual(period.opens_at, opens.replace(microsecond=0))
        self.assertEqual(period.academic_year_id, values["academic_year"])
        edit = reverse("bookings:staff_booking_period_update", args=[self.building.pk, period.pk])
        self.assertContains(self.client.get(edit), values["opens_at"])
        self.assertEqual(self.client.post(edit, {**values, "name": "Edited intake"}).status_code, 302)

        self.client.force_login(self.organizer.user)
        discovery = self.student_url("create")
        for boundary, expected in ((self.period.opens_at, True), (period.closes_at, False)):
            with patch("apps.bookings.views.timezone.now", return_value=boundary):
                page = self.client.get(discovery, self.data())
                self.assertEqual(page.context["page_obj"].paginator.count > 0, expected)

    def test_classified_period_protects_its_academic_year(self):
        year = AcademicYear.objects.create(
            name="Past reporting year",
            start_date=self.day - timedelta(days=730),
            end_date=self.day - timedelta(days=365),
            is_active=False,
        )
        self.period.academic_year = year
        self.period.save(update_fields=["academic_year"])
        with self.assertRaisesMessage(ConflictError, "referenced by other records"):
            AcademicYearService.delete(actor=self.admin, academic_year=year)
        self.period.refresh_from_db()
        self.assertEqual(self.period.academic_year, year)

    def test_deadline_command_closes_due_requests_once(self):
        spare_room = RoomService.create_room(actor=self.admin, floor=self.floor)
        completed = self.submit(self.competitor, room=spare_room)
        self.set_strategy(Building.AllocationStrategy.AUTOMATIC)
        BookingService.approve_solo(
            actor=self.manager, booking_id=completed.pk, check_in_deadline=self.day,
        )
        waiting = self.submit(group=True)
        solo = self.submit(self.invitee)
        BookingRequest.objects.filter(pk__in=[waiting.pk, solo.pk, completed.pk]).update(
            expires_at=timezone.now(),
        )
        out = StringIO()
        call_command("process_booking_deadlines", stdout=out)
        self.assertIn("Expired 2, skipped 0, failed 0.", out.getvalue())
        for booking in (waiting, solo):
            booking.refresh_from_db()
            self.assertEqual(booking.status, BookingRequest.Status.EXPIRED)
            self.assertFalse(self.holds(booking).exists())

        room = RoomService.create_room(actor=self.admin, floor=self.floor)
        pending = self.submit(group=True, room=room)
        self.accept(pending)
        BookingRequest.objects.filter(pk=pending.pk).update(expires_at=timezone.now())
        out = StringIO()
        call_command("process_booking_deadlines", stdout=out)
        self.assertIn("Expired 1, skipped 0, failed 0.", out.getvalue())
        pending.refresh_from_db()
        self.assertEqual(pending.status, BookingRequest.Status.EXPIRED)
        self.assertFalse(self.holds(pending).exists())

        deferred = self.submit(group=True, room=room)
        self.accept(deferred)
        self.legacy_approval(deferred, Building.AllocationStrategy.RECOMMENDED)
        BookingRequest.objects.filter(pk=deferred.pk).update(expires_at=timezone.now())
        out = StringIO()
        call_command("process_booking_deadlines", stdout=out)
        self.assertIn("Expired 1, skipped 0, failed 0.", out.getvalue())
        deferred.refresh_from_db()
        self.assertEqual(deferred.status, BookingRequest.Status.EXPIRED)
        self.assertEqual(deferred.allocation_request.status, AllocationRequest.Status.CANCELLED)
        self.assertFalse(self.holds(deferred).exists())
        self.assertEqual(Assignment.objects.count(), 1)
        out = StringIO()
        call_command("process_booking_deadlines", stdout=out)
        self.assertIn("Expired 0, skipped 0, failed 0.", out.getvalue())

    def test_exact_approval_ignores_strategy_and_is_replay_safe(self):
        for strategy in Building.AllocationStrategy.values:
            with self.subTest(strategy=strategy):
                with transaction.atomic():
                    self.set_strategy(strategy)
                    booking = self.submit()
                    held = self.holds(booking).get().bed
                    for _ in range(2):
                        result = BookingService.approve_solo(
                            actor=self.manager, booking_id=booking.pk, check_in_deadline=self.day,
                        )
                        self.assertIsNotNone(result.closed_at)
                    assignment = Assignment.objects.get()
                    self.assertEqual(assignment.bed, held)
                    self.assertEqual(assignment.status, Assignment.Status.RESERVED)
                    self.assertEqual(assignment.allocation_member.allocation_request.booking_request_id, booking.pk)
                    self.assertIsNone(assignment.transfer_request_id)
                    # The fixture's building authorization begins on the scheduled day.
                    # A2 approval must preserve the bed through an actual-date arrival.
                    arrival = datetime.combine(self.day, time(12), ZoneInfo(self.campus.timezone))
                    with patch("django.utils.timezone.now", return_value=arrival):
                        checked_in = AssignmentService.check_in(actor=self.manager, assignment=assignment)
                    self.assertEqual(checked_in.status, Assignment.Status.CHECKED_IN)
                    self.assertEqual(checked_in.bed, held)
                    transaction.set_rollback(True)

    def test_group_reservation_failure_rolls_back_approval_and_all_holds(self):
        from apps.assignments.services import allocation_service
        booking = self.submit(group=True)
        self.accept(booking)
        save = allocation_service._save_assignment_for_member
        def fail_second(member, bed, schedule, now):
            if Assignment.objects.exists():
                raise RuntimeError("Injected second reservation failure")
            return save(member, bed, schedule, now)
        with patch.object(allocation_service, "_save_assignment_for_member", side_effect=fail_second):
            with self.assertRaisesMessage(RuntimeError, "Injected second reservation failure"):
                BookingService.approve_group(
                    actor=self.manager, booking_id=booking.pk, check_in_deadline=self.day,
                )
        booking.refresh_from_db()
        self.assertEqual(booking.status, BookingRequest.Status.PENDING_ADMIN_REVIEW)
        self.assertEqual(self.holds(booking).count(), 2)
        self.assertFalse(Assignment.objects.exists())
        self.assertFalse(AllocationRequest.objects.exists())
        BookingService.approve_group(actor=self.manager, booking_id=booking.pk, check_in_deadline=self.day)
        self.assertEqual(
            dict(Assignment.objects.values_list("student_id", "bed_id")),
            dict(booking.participants.values_list("student_id", "selected_bed_id")),
        )

    def test_out_of_configuration_and_foreign_room_beds_are_rejected(self):
        invalid = self.room.beds.get(position=2)
        data = self.data()
        Bed.objects.filter(pk=invalid.pk).update(position=9)
        page = self.client.get(self.student_url("create"), data)
        self.assertEqual(page.context["selected_room"].uncommitted_beds, 1)
        self.assertNotIn("Bed 9", [label for _, label in page.context["form"].bed_choices[0].field.choices])
        self.assertEqual(self.client.post(self.student_url("create"), data).status_code, 200)
        other = RoomService.create_room(actor=self.admin, floor=self.floor).beds.first()
        self.assertEqual(self.client.post(
            self.student_url("create"), {**data, f"bed_{self.organizer.pk}": other.pk},
        ).status_code, 200)
        self.assertFalse(BookingRequest.objects.exists())

    def test_open_legacy_group_requires_new_selection_or_manager_cancellation(self):
        booking = self.submit(group=True)
        booking.participants.update(selected_bed=None)
        self.client.force_login(self.invitee.user)
        response = self.client.post(self.student_url("invitation", booking), {"response": "accept"})
        self.assertContains(response, "legacy invitation")
        self.assertFalse(self.holds(booking).exists())
        cancel = self.staff_url("cancel_legacy", booking)
        self.client.force_login(self.staff)
        self.assertEqual(self.client.post(cancel, {"reason": "Resubmit exact beds"}).status_code, 403)
        self.client.force_login(self.manager)
        self.assertRedirects(self.client.post(cancel, {"reason": "Resubmit exact beds"}), self.staff_url("detail", booking))
        booking.refresh_from_db()
        self.assertEqual(booking.status, BookingRequest.Status.CANCELLED)

    def test_review_outcomes_rejection_expiry_and_invalidation(self):
        initial = self.submit()
        self.client.force_login(self.manager)
        reject = self.staff_url("reject", initial)
        self.assertContains(self.client.get(reject), "Reject booking")
        self.assertEqual(self.client.post(reject, {"reason": "Test outcome"}).status_code, 302)
        initial.refresh_from_db()
        self.assertEqual(initial.status, BookingRequest.Status.REJECTED)
        self.assertFalse(self.holds(initial).exists())

        due = self.submit()
        BookingRequest.objects.filter(pk=due.pk).update(expires_at=timezone.now())
        self.assertContains(self.client.post(self.staff_url("approve", due), self.reviewed_schedule(due), follow=True), "Booking outcome: Expired")
        self.assertFalse(self.holds(due).exists())

        ineligible = self.submit()
        Student.objects.filter(pk=self.organizer.pk).update(eligibility_status=Student.EligibilityStatus.INELIGIBLE)
        result = self.client.post(self.staff_url("approve", ineligible), self.reviewed_schedule(ineligible), follow=True)
        self.assertContains(result, "Booking outcome: Invalidated")
        self.assertFalse(self.holds(ineligible).exists())
        self.assertFalse(Assignment.objects.exists())
        self.assertFalse(AllocationRequest.objects.exists())


class CurrentAccommodationDiscoveryTests(BookingFixtures, TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.set_up_booking_data()

    def test_book_a_bed_opens_the_booking_form_before_selecting_a_date(self):
        self.client.force_login(self.competitor.user)
        url = self.student_url("create")
        page = self.client.get(url)
        self.assertContains(page, f'<a class="btn btn-dark flex-fill" href="{url}?stage=select">Book a bed</a>', html=True)
        self.assertNotContains(page, 'name="planned_check_in"')

        booking_form = self.client.get(url, {"stage": "select"})
        self.assertTemplateUsed(booking_form, "bookings/student/booking_form.html")
        self.assertContains(booking_form, 'name="planned_check_in"')
        self.assertEqual(booking_form.context["room_cards"], [])
        dated = self.client.get(url, {"stage": "select", "planned_check_in": self.day.isoformat()})
        self.assertTemplateUsed(dated, "bookings/student/booking_form.html")
        self.assertIn(self.room.pk, [room.pk for room in dated.context["room_cards"]])
        self.assertFalse(BookingRequest.objects.exists())

        BookingPeriod.objects.filter(pk=self.period.pk).update(closes_at=timezone.now())
        closed = self.client.get(url)
        self.assertContains(closed, '<button class="btn btn-dark flex-fill" type="button" disabled>Book a bed</button>', html=True)
        unavailable = self.client.get(url, {"stage": "select", "planned_check_in": self.day.isoformat()})
        self.assertEqual(unavailable.context["room_cards"], [])

    def test_current_inventory_is_read_only_and_separate_from_closed_or_upcoming_periods(self):
        self.client.force_login(self.competitor.user)
        url = self.student_url("create")
        initial = self.client.get(url)
        self.assertContains(initial, self.building.name)
        self.assertContains(initial, self.room.full_code)
        self.assertEqual(initial.context["inventory"]["physical"], 2)
        self.assertEqual(initial.context["inventory"]["uncommitted"], 2)
        booking = self.submit()
        room = self.client.get(url, {"room_id": self.room.pk})
        self.assertContains(room, "Held")
        self.assertContains(room, "Uncommitted")
        self.assertNotContains(room, self.organizer.full_name)
        now = timezone.now()
        BookingPeriod.objects.filter(pk=self.period.pk).update(
            opens_at=now - timedelta(days=2), closes_at=now - timedelta(days=1),
        )
        BookingPeriod.objects.create(
            building=self.building, name="Next intake",
            opens_at=now + timedelta(days=1), closes_at=now + timedelta(days=2),
        )
        closed = self.client.get(url, {"floor": self.floor.pk})
        self.assertContains(closed, "No booking period is currently open.")
        self.assertContains(closed, "Next intake")
        self.assertEqual(closed.context["inventory"]["uncommitted"], 1)
        dated = self.client.get(url, {"planned_check_in": self.day.isoformat()})
        self.assertEqual(dated.context["room_cards"], [])
        self.assertEqual(BookingRequest.objects.count(), 1)
        self.assertEqual(self.holds(booking).count(), 1)
        self.assertFalse(Assignment.objects.exists())

    def test_future_and_missing_authorization_and_forged_inventory_ids(self):
        url = self.student_url("create")
        self.client.force_login(self.organizer.user)
        future = self.client.get(url)
        self.assertContains(future, "You have no effective campus placement.")
        self.assertContains(future, "A future building designation is recorded")
        self.assertNotContains(future, self.room.full_code)
        self.assertEqual(self.client.get(url, {"room_id": self.room.pk}).status_code, 404)
        self.assertContains(self.client.get(url, self.data()), "Choose beds")
        self.client.force_login(self.competitor.user)
        self.assertEqual(self.client.get(url, {"building_id": self.building.pk + 1}).status_code, 404)
        self.assertEqual(self.client.get(url, {"floor": "foreign"}).status_code, 404)
        self.competitor.campus_assignments.get().building_placements.all().delete()
        missing = self.client.get(url)
        self.assertContains(missing, "You have no effective building designation")
        self.assertNotContains(missing, self.room.full_code)
        stale = self.client.get(url, {"planned_check_in": self.day.isoformat(), "room_id": self.room.pk})
        self.assertIsNone(stale.context["selected_room"])

    def test_room_directory_query_count_does_not_grow_with_rows(self):
        self.client.force_login(self.competitor.user)
        url = self.student_url("create")
        with CaptureQueriesContext(connection) as baseline:
            response = self.client.get(url)
        self.assertEqual(response.context["page_obj"].paginator.count, 1)
        Floor.objects.filter(pk=self.floor.pk).update(max_rooms_per_floor=6)
        for _ in range(4):
            RoomService.create_room(actor=self.admin, floor=self.floor)
        with CaptureQueriesContext(connection) as populated:
            response = self.client.get(url)
        self.assertEqual(response.context["page_obj"].paginator.count, 5)
        self.assertEqual(len(baseline), len(populated))

    def test_group_progress_and_terminal_outcome_follow_persisted_records(self):
        booking = self.submit(group=True)
        self.client.force_login(self.invitee.user)
        url = self.student_url("detail", booking)
        invitation = self.client.get(url)
        self.assertContains(invitation, "Your response is required")
        self.assertContains(invitation, "Awaiting student confirmation")
        self.assertNotContains(invitation, "Physical check-in recorded")
        self.accept(booking)
        self.assertContains(self.client.get(url), "Pending administrative review")
        self.client.force_login(self.competitor.user)
        self.assertEqual(self.client.get(url).status_code, 404)
        solo = self.submit(student=self.competitor, room=RoomService.create_room(
            actor=self.admin, floor=self.floor,
        ))
        BookingService.reject_solo(actor=self.manager, booking_id=solo.pk, reason="Review reason")
        terminal = self.client.get(self.student_url("detail", solo))
        self.assertContains(terminal, "Rejected")
        self.assertContains(terminal, "Review reason")
        self.assertNotContains(terminal, "Physical check-in recorded")
        self.assertNotContains(terminal, "Participants")


class BookingContentionTests(BookingFixtures, TransactionTestCase):
    def setUp(self):
        self.assertEqual(connection.vendor, "postgresql")
        self.set_up_booking_data()

    def race(self, *actions):
        start = Barrier(len(actions), timeout=5)

        def run(action):
            try:
                with connections["default"].cursor() as cursor:
                    cursor.execute("SET lock_timeout = '5s'")
                    cursor.execute("SET statement_timeout = '10s'")
                start.wait()
                return action()
            except ConflictError:
                return "conflict"
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=len(actions)) as pool:
            attempts = [pool.submit(run, action) for action in actions]
            return [attempt.result(timeout=20) for attempt in attempts]

    def test_last_acceptance_competes_with_solo_and_admin_for_same_room(self):
        booking = self.submit(group=True)
        year = self.competitor.campus_assignments.get().academic_year
        fourth = make_student("TEST204", self.campus, year, building=self.building, actor=self.admin)
        self.set_strategy(Building.AllocationStrategy.AUTOMATIC)
        results = self.race(
            lambda: self.accept(booking),
            lambda: self.submit(self.competitor),
            lambda: AllocationService.execute_automatic_allocation(
                actor=self.admin, student=fourth, building=self.building,
                expected_check_in=self.day, check_in_deadline=self.day,
            ),
        )
        self.assertTrue("conflict" in results or results[0].status == BookingRequest.Status.INVALIDATED)
        held = set(BookingHold.objects.filter(closed_at__isnull=True).values_list("bed_id", flat=True))
        reserved = set(Assignment.objects.values_list("bed_id", flat=True))
        self.assertFalse(held & reserved)
        self.assertLessEqual(len(held) + len(reserved), 2)
        self.assertIn(self.holds(booking).count(), (0, 2))

    def test_last_acceptance_and_withdrawal_cannot_leave_holds(self):
        booking = self.submit(group=True)
        self.race(
            lambda: self.accept(booking),
            lambda: BookingService.withdraw_solo(actor=self.organizer.user, booking_id=booking.pk),
        )
        booking.refresh_from_db()
        self.assertEqual(booking.status, BookingRequest.Status.CANCELLED)
        self.assertFalse(self.holds(booking).exists())
        self.assertFalse(Assignment.objects.exists())

    def test_last_acceptance_and_deadline_recheck_cannot_leave_holds(self):
        booking = self.submit(group=True)
        BookingRequest.objects.filter(pk=booking.pk).update(expires_at=timezone.now())
        self.race(
            lambda: self.accept(booking),
            lambda: BookingService.expire_solo(booking_id=booking.pk),
        )
        booking.refresh_from_db()
        self.assertEqual(booking.status, BookingRequest.Status.EXPIRED)
        self.assertFalse(self.holds(booking).exists())


    def test_two_solo_submissions_for_the_same_bed_do_not_substitute(self):
        first, second = self.race(lambda: self.submit(), lambda: self.submit(self.competitor))
        self.assertEqual([first, second].count("conflict"), 1)
        self.assertEqual(BookingRequest.objects.count(), 1)
        self.assertEqual(BookingHold.objects.get().bed.position, 2)

    def test_approval_and_withdrawal_are_serialized(self):
        booking = self.submit()
        self.race(
            lambda: BookingService.approve_solo(
                actor=self.manager, booking_id=booking.pk, check_in_deadline=self.day,
            ),
            lambda: BookingService.withdraw_solo(actor=self.organizer.user, booking_id=booking.pk),
        )
        booking.refresh_from_db()
        self.assertFalse(self.holds(booking).exists())
        self.assertIn(booking.status, [BookingRequest.Status.APPROVED, BookingRequest.Status.CANCELLED])
        self.assertEqual(Assignment.objects.count(), int(booking.status == BookingRequest.Status.APPROVED))


class BookingMigrationTests(BookingFixtures, TransactionTestCase):
    def test_legacy_upgrade_records_stay_unclassified_and_unselected(self):
        self.set_up_booking_data()
        booking = self.submit(group=True)
        self.accept(booking)
        allocation = self.legacy_approval(booking, AllocationRequest.AllocationStrategy.MANUAL)
        old = [("bookings", "0001_initial")]
        current = [("bookings", "0002_exact_bed_booking")]
        executor = MigrationExecutor(connection)
        profile_rollback = executor.migration_plan([("profiles", "0013_link_historical_decisions")])
        self.assertNotIn(current[0], {(migration.app_label, migration.name) for migration, _ in profile_rollback})
        # Roll back both DDL directions so the rest of the regression suite
        # inherits the original migrated schema, even if a replay assertion fails.
        with transaction.atomic():
            MigrationExecutor(connection).migrate(old)
            output = StringIO()
            call_command("check_booking_reconciliation", stdout=output)
            self.assertIn("Open legacy approvals with holds: 1", output.getvalue())
            self.assertIn("Unclassified periods: 1", output.getvalue())

            MigrationExecutor(connection).migrate(current)
            self.period.refresh_from_db()
            self.assertIsNone(self.period.academic_year_id)
            self.assertEqual(booking.participants.filter(selected_bed__isnull=True).count(), 2)
            self.assertEqual(self.holds(booking).count(), 2)
            self.assertEqual(AllocationRequest.objects.get(booking_request=booking).pk, allocation.pk)
            self.assertFalse(Assignment.objects.exists())
            transaction.set_rollback(True)

        self.period.refresh_from_db(fields=["academic_year"])
        self.assertIn(current[0], MigrationExecutor(connection).loader.applied_migrations)
