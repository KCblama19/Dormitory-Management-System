from datetime import timedelta
from unittest.mock import patch

from django.core.management import call_command
from django.db import transaction
from django.test import Client, RequestFactory, TestCase
from django.urls import reverse
from django.utils import timezone

from apps.assignments.tests import LifecycleFixtures, make_staff
from apps.bookings.models import BookingRequest
from apps.bookings.services.booking_service import BookingService
from apps.bookings.tests import BookingFixtures
from apps.profiles.staff.models.staff_models import Staff

from .models import Notification
from .selectors import inbox, preview
from .services import publish


class BookingNotificationTests(BookingFixtures, TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.set_up_booking_data()

    def recipients(self, event, booking):
        return set(Notification.objects.filter(event=event, target_id=booking.pk).values_list("recipient_id", flat=True))

    def test_group_invitation_and_final_consent_target_the_right_people(self):
        booking = self.submit(group=True)
        self.assertEqual(self.recipients("booking_invited", booking), {self.invitee.user_id})
        self.assertEqual(self.recipients("booking_submitted", booking), {self.organizer.user_id})
        self.assertFalse(self.recipients("booking_review", booking))
        self.accept(booking)
        self.accept(booking)
        self.assertEqual(self.recipients("booking_accepted", booking), {self.organizer.user_id})
        self.assertEqual(self.recipients("booking_review", booking), {self.manager.pk})
        self.assertEqual(Notification.objects.filter(event="booking_review", target_id=booking.pk).count(), 1)

    def test_rollback_and_rejection(self):
        with transaction.atomic():
            booking = self.submit()
            self.assertEqual(self.recipients("booking_submitted", booking), {self.organizer.user_id})
            transaction.set_rollback(True)
        self.assertFalse(BookingRequest.objects.filter(pk=booking.pk).exists())
        self.assertFalse(self.recipients("booking_submitted", booking))
        booking = self.submit()
        BookingService.reject_solo(actor=self.manager, booking_id=booking.pk, reason="Fixture decision")
        self.assertEqual(self.recipients("booking_rejected", booking), {self.organizer.user_id})

    def test_exact_approval_notifies_once_and_keeps_the_booking_destination(self):
        booking = self.submit()
        hold = self.holds(booking).get()
        for _ in range(2):
            BookingService.approve_solo(actor=self.manager, booking_id=booking.pk,
                                        check_in_deadline=self.day, reviewed_beds={str(self.organizer.pk): str(hold.bed_id)})
        notice = Notification.objects.get(event="booking_approved", target_id=booking.pk)
        self.assertEqual(notice.recipient_id, self.organizer.user_id)
        self.client.force_login(self.organizer.user)
        self.assertRedirects(self.client.get(reverse("notifications:open", args=[notice.pk])),
                             self.student_url("detail", booking))

    def test_scope_rechecked_for_both_history_and_destination(self):
        booking = self.submit()
        notice = Notification.objects.get(event="booking_review", target_id=booking.pk)
        url = reverse("notifications:open", args=[notice.pk])
        self.client.force_login(self.manager)
        self.assertRedirects(self.client.get(url), self.staff_url("detail", booking))
        notice.refresh_from_db()
        self.assertIsNone(notice.read_at)
        Staff.objects.filter(user=self.manager).update(role=Staff.Role.BUILDING_STAFF)
        self.assertEqual(self.client.get(url).status_code, 404)
        self.assertFalse(inbox(self.manager.__class__.objects.get(pk=self.manager.pk)).filter(pk=notice.pk).exists())

    def test_deleted_target_returns_to_feed(self):
        publish("booking_submitted", recipients=[self.organizer.user_id], target=999999)
        orphan = Notification.objects.get(event="booking_submitted")
        self.client.force_login(self.organizer.user)
        response = self.client.get(reverse("notifications:open", args=[orphan.pk]), follow=True)
        self.assertContains(response, "related record is no longer available")


class HousingNotificationTests(LifecycleFixtures, TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.make_lifecycle_fixtures()

    def test_scheduler_deduplicates_and_filters_operations_scope(self):
        reservation = self.reserve(days=1)
        other = make_staff("OUTSCOPE", self.transfer_target().building, Staff.Role.BUILDING_STAFF)
        call_command("process_assignment_deadlines", verbosity=0)
        call_command("process_assignment_deadlines", verbosity=0)
        notices = Notification.objects.filter(event="arrival_due", target_id=reservation.pk)
        self.assertCountEqual(notices.values_list("recipient_id", flat=True),
                              [self.student.user_id, self.staff.pk, self.manager.pk])
        self.assertFalse(notices.filter(recipient=other).exists())
        with patch("django.utils.timezone.now", return_value=timezone.now() + timedelta(days=5)):
            call_command("process_assignment_deadlines", verbosity=0)
            call_command("process_assignment_deadlines", verbosity=0)
        self.assertEqual(Notification.objects.filter(event="reservation_expired", target_id=reservation.pk,
                                                     recipient=self.student.user).count(), 1)

    def test_cross_building_transfer_review_goes_to_global_admin(self):
        source = self.occupied()
        admin = self.admin.__class__.objects.create_superuser(email="reviewer@example.test", password="FixtureOnly!")
        transfer = self.coordinated(source, self.transfer_target(cross_campus=True))
        self.assertCountEqual(Notification.objects.filter(event="transfer_review", target_id=transfer.source_assignment_id)
                              .values_list("recipient_id", flat=True), [admin.pk])


class NotificationFeedTests(BookingFixtures, TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.set_up_booking_data()
        for index in range(26):
            publish("activated", recipients=[cls.organizer.user_id], occurrence=index)
        publish("activated", recipients=[cls.invitee.user_id], occurrence=0)

    def setUp(self):
        self.client.force_login(self.organizer.user)
        self.feed = reverse("notifications:feed")
        self.other = Notification.objects.get(recipient=self.invitee.user, event="activated")

    def test_read_state_is_recipient_only_and_idempotent(self):
        booking = self.submit()
        own = Notification.objects.get(recipient=self.organizer.user, event="booking_submitted")
        mark = reverse("notifications:mark-read", args=[own.pk])
        self.assertEqual(self.client.get(mark).status_code, 405)
        self.assertEqual(self.client.post(reverse("notifications:mark-read", args=[self.other.pk])).status_code, 404)
        self.assertRedirects(self.client.post(mark, {"next": "https://example.test"}), self.feed)
        own.refresh_from_db()
        first_read = own.read_at
        self.assertIsNotNone(first_read)
        self.client.post(mark)
        own.refresh_from_db()
        self.assertEqual(own.read_at, first_read)
        booking.refresh_from_db()
        self.assertEqual(booking.status, BookingRequest.Status.PENDING_ADMIN_REVIEW)
        self.assertRedirects(self.client.post(reverse("notifications:mark-all-read"), {"view": "unread"}),
                             self.feed + "?view=unread")
        self.assertFalse(inbox(self.organizer.user).filter(read_at__isnull=True).exists())
        self.other.refresh_from_db()
        self.assertIsNone(self.other.read_at)
        self.assertContains(self.client.get(self.feed + "?view=unread"), "no unread notifications")

    def test_csrf_and_anonymous_requests(self):
        client = Client(enforce_csrf_checks=True)
        url = reverse("notifications:mark-all-read")
        self.assertEqual(client.get(self.feed).status_code, 302)
        client.force_login(self.organizer.user)
        self.assertEqual(client.post(url).status_code, 403)
        client.get(self.feed)
        self.assertEqual(client.post(url, {"csrfmiddlewaretoken": client.cookies["csrftoken"].value}).status_code, 302)

    def test_pagination_and_bounded_preview_with_unread_count(self):
        response = self.client.get(self.feed + "?page=2&view=unread")
        self.assertEqual(response.context["page"].number, 2)
        self.assertLess(len(response.context["page"].object_list), 20)
        count = response.context["page"].paginator.count
        request = RequestFactory().get(self.feed)
        request.user = self.organizer.user
        with self.assertNumQueries(2):
            header = preview(request)["notification_preview"]
            self.assertEqual(header["unread"], count)
            self.assertEqual(len(header["recent"]), 5)
        self.assertContains(response, f"Notifications ({count} unread)")
        self.assertContains(response, "Previous")
        self.assertContains(response, "?page=1&amp;view=unread")
