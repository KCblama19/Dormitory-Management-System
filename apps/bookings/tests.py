from datetime import date, timedelta
from zoneinfo import ZoneInfo

from django.db import connection
from django.test import Client, TestCase
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import User
from apps.accommodations.services.room_service import RoomService
from apps.accommodations.tests import make_hierarchy
from apps.assignments.models import Assignment
from apps.assignments.tests import make_staff, make_student, make_year
from apps.bookings.models.booking_models import (
    BookingHold,
    BookingParticipant,
    BookingPeriod,
    BookingRequest,
)
from apps.bookings.models.roommates_models import RoommateGroup
from apps.bookings.services.booking_service import BookingService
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
        room = RoomService.create_room(actor=self.admin, floor=self.floor)
        building = self.floor.building
        now = timezone.now()
        period = BookingPeriod.objects.create(
            building=building, name="Fictional booking period",
            opens_at=now - timedelta(days=1), closes_at=now + timedelta(days=2),
        )
        booking = BookingService.submit_group(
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
