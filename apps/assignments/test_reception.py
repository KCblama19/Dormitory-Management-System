from datetime import datetime, timedelta, timezone as utc
from unittest.mock import patch

from django.db.models import Value
from django.test import TestCase, TransactionTestCase
from django.urls import reverse

from apps.accommodations.models import Building
from apps.assignments import tests as assignment_tests
from apps.assignments.models import Assignment
from apps.assignments.services.assignment_service import AssignmentService
from apps.assignments.services.reception import confirm_reception, reviewed_mapping
from apps.assignments.services.transfer_service import TransferService
from apps.assignments.tests import LifecycleFixtures, make_student, make_year
from apps.bookings.tests import BookingFixtures
from apps.core.models.audit import AuditRecord
from apps.notifications.models import Notification


def booking_year(building):
    year = make_year(building)
    year.start_date -= timedelta(days=2)
    year.save(update_fields=["start_date"])
    return year


class ReceptionClient:
    def queue(self, actor, queue="arrivals", **filters):
        self.client.force_login(actor)
        return self.client.get(reverse("assignments:reception"), {"queue": queue, **filters})

    def review(self, page, *rows):
        return self.client.post(page.wsgi_request.get_full_path(), {
            "action": "review", "shown": page.context["shown"], "selected": [row.pk for row in rows],
        })

    def confirm(self, review, **values):
        return self.client.post(review.context["return_url"], {
            "action": "confirm", "confirmed": "yes", "token": review.context["token"], **values,
        }, follow=True)

    def slip(self, row):
        return self.client.get(reverse("assignments:assignment-slip", args=[row.pk]))


class ReceptionTests(ReceptionClient, LifecycleFixtures, TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.make_lifecycle_fixtures()
        cls.second = make_student("RECEPTION2", cls.building.campus, cls.year, building=cls.building, actor=cls.admin)

    def test_queue_scope_search_and_individual_early_review(self):
        row = self.reserve(days=1)
        with self.subTest("student"):
            self.assertEqual(self.queue(self.student.user).status_code, 403)
            self.assertContains(self.slip(row), self.student.student_id)
        for actor in (self.admin, self.manager, self.staff):
            page = self.queue(actor, q=self.student.student_id, location=row.bed.code, day=row.expected_check_in)
            self.assertContains(page, "Early approval required.")
            self.assertEqual(page.context["page_obj"].paginator.count, 1)
        review = self.client.post(page.wsgi_request.get_full_path(), {"individual": row.pk})
        self.assertContains(review, row.bed.code)
        self.confirm(review, confirmed="")
        row.refresh_from_db()
        self.assertEqual(row.status, Assignment.Status.RESERVED)
        self.confirm(review)
        row.refresh_from_db()
        self.assertEqual(row.status, Assignment.Status.CHECKED_IN)
        self.assertEqual(row.early_check_in_approved_by, self.staff)
        self.confirm(review)
        self.assertEqual(AuditRecord.objects.filter(event="assignment.checked_in", reference=row.pk).count(), 1)
        self.assertEqual(Notification.objects.filter(event="checked_in", target_id=row.pk).count(), 1)

    def test_checkout_requires_student_request_and_manager_confirmation(self):
        row = self.occupied()
        request = AssignmentService.request_checkout(
            actor=self.student.user, assignment=row, requested_checkout_date=self.day,
        )
        page = self.queue(self.staff, "departures", day=self.day)
        self.assertContains(page, "A manager or global administrator")
        denied = self.client.post(page.wsgi_request.get_full_path(), {"individual": row.pk})
        self.assertEqual(denied.status_code, 409)
        page = self.queue(self.manager, "departures", day=self.day)
        review = self.review(page, row)
        self.assertContains(review, "Pending checkout request")
        self.assertContains(self.confirm(review), "Completed 1 reception")
        row.refresh_from_db()
        request.refresh_from_db()
        self.assertEqual(row.status, Assignment.Status.CHECKED_OUT)
        self.assertEqual(row.actual_check_out, request.departure_verified_at)
        self.assertEqual(request.decided_by, self.manager)

    def test_duplicate_selection_fails_before_review(self):
        first, second = self.reserve(), self.reserve(self.second)
        page = self.queue(self.manager)
        response = self.client.post(page.wsgi_request.get_full_path(), {
            "action": "review", "shown": page.context["shown"], "selected": [first.pk, first.pk],
        }, follow=True)
        self.assertContains(response, "Select each assignment only once.")
        self.assertEqual(Assignment.objects.filter(status=Assignment.Status.RESERVED).count(), 2)

    def test_confirmation_rolls_back_an_earlier_success(self):
        first, second = self.reserve(), self.reserve(self.second)
        page = self.queue(self.manager)
        review = self.review(page, first, second)
        self.assertContains(review, first.bed.code)
        self.assertContains(review, second.bed.code)
        AssignmentService.cancel_reservation(actor=self.manager, assignment=second, reason="Fictional change")
        self.assertContains(self.confirm(review), self.second.full_name)
        first.refresh_from_db()
        self.assertEqual(first.status, Assignment.Status.RESERVED)
        self.assertFalse(AuditRecord.objects.filter(event="assignment.checked_in").exists())
        self.assertFalse(Notification.objects.filter(event="checked_in").exists())
        self.assertContains(self.slip(second), "Cancelled")

    def test_bulk_arrival_preserves_native_selection_across_pages(self):
        first, second = self.reserve(), self.reserve(self.second)
        with patch("apps.assignments.views.reception_views.PAGE_SIZE", 1):
            page = self.queue(self.staff)
            self.assertEqual(page.context["navigation"][0][2], 2)
            visible = page.context["page_obj"][0]
            page_two = self.client.post(page.wsgi_request.get_full_path(), {
                "action": "next", "shown": page.context["shown"], "selected": [visible.pk],
            }, follow=True)
            self.assertEqual(page_two.context["selected_count"], 1)
            review = self.review(page_two, page_two.context["page_obj"][0])
            self.assertContains(review, first.bed.code)
            self.assertContains(review, second.bed.code)
            self.assertContains(self.confirm(review), "Completed 2 reception")
        self.assertContains(self.queue(self.staff, "recent"), "Arrived", count=2)
        self.assertEqual(Assignment.objects.filter(status=Assignment.Status.CHECKED_IN).count(), 2)

    def test_cross_building_slip_filters_and_forged_selection(self):
        other = self.transfer_target().building
        other_staff = self.staff.staff_profile
        other_staff.building = other
        other_staff.save(update_fields=["building"])
        row = self.reserve()
        page = self.queue(self.staff)
        self.assertNotContains(page, self.student.student_id)
        self.assertEqual(self.slip(row).status_code, 404)
        self.assertEqual(self.client.post(page.wsgi_request.get_full_path(), {"individual": row.pk}).status_code, 403)
        self.assertEqual(self.queue(self.staff, campus=self.building.campus_id, building=self.building.pk).status_code, 400)

    def test_campus_calendar_and_closed_arrival_window(self):
        row = self.reserve(grace=0)
        zone = datetime.combine(self.day, datetime.min.time(), tzinfo=utc.utc)
        reference = zone + timedelta(hours=18)
        campus = self.building.campus
        campus.timezone = "Asia/Shanghai"
        campus.save(update_fields=["timezone"])
        # Align PostgreSQL's statement timestamp with the synthetic application clock.
        with patch("apps.assignments.selectors.Now", return_value=Value(reference)):
            with patch("django.utils.timezone.now", return_value=reference):
                page = self.queue(self.staff, "overdue")
                self.assertContains(page, "Check-in window closed")
                self.assertNotContains(page, "Review check-in")
                self.assertContains(self.slip(row), "Check-in window closed")

    def test_transfer_destination_stays_in_move_workflow(self):
        source = self.occupied()
        transfer = self.transfer(source)
        TransferService.approve_transfer(actor=self.manager, transfer_request=transfer, approved_move_date=self.day)
        page = self.queue(self.manager)
        self.assertContains(page, "Review transfer")
        self.assertNotContains(page, "Review check-in")
        source.refresh_from_db()
        self.assertEqual(source.status, Assignment.Status.CHECKED_IN)


class ReceptionBookingTests(ReceptionClient, BookingFixtures, TestCase):
    @classmethod
    def setUpTestData(cls):
        with patch("apps.bookings.tests.make_year", side_effect=booking_year):
            cls.set_up_booking_data()

    def approve_group_booking(self):
        self.set_strategy(Building.AllocationStrategy.AUTOMATIC)
        booking = self.submit(group=True)
        self.accept(booking)
        self.client.force_login(self.manager)
        url = self.staff_url("approve", booking)
        self.assertEqual(self.client.post(url, self.reviewed_schedule(booking)).status_code, 302)
        return booking

    def test_group_partial_arrival_multi_print_and_bulk_departure(self):
        booking = self.approve_group_booking()
        first = Assignment.objects.get(student=self.organizer)
        second = Assignment.objects.get(student=self.invitee)
        allocation = booking.allocation_request
        page = self.queue(self.staff, group=allocation.pk)
        self.assertContains(page, self.group.name)
        self.assertContains(self.confirm(self.review(page, first)), "Completed 1 reception")
        first.refresh_from_db()
        second.refresh_from_db()
        self.assertEqual(first.status, Assignment.Status.CHECKED_IN)
        self.assertEqual(second.status, Assignment.Status.RESERVED)
        self.assertEqual(second.bed_id, booking.participants.get(student=self.invitee).selected_bed_id)
        printed = self.client.get(reverse("assignments:allocation-slips", args=[allocation.pk]))
        self.assertContains(printed, 'class="reservation-sheet', count=2)
        first_sheet, second_sheet = printed.content.decode().split('<article class="reservation-sheet')[1:]
        self.assertNotIn(self.invitee.student_id, first_sheet)
        self.assertNotIn(self.organizer.student_id, second_sheet)
        self.client.force_login(self.organizer.user)
        self.assertContains(self.slip(first), self.organizer.student_id)
        self.assertEqual(self.slip(second).status_code, 404)
        self.assertEqual(self.client.get(reverse("assignments:allocation-slips", args=[allocation.pk])).status_code, 403)
        page = self.queue(self.staff, group=allocation.pk)
        self.confirm(self.review(page, second))
        for row in (first, second):
            AssignmentService.request_checkout(actor=row.student.user, assignment=row, requested_checkout_date=self.day)
        page = self.queue(self.manager, "departures", group=allocation.pk)
        self.assertContains(self.confirm(self.review(page, first, second)), "Completed 2 reception")
        self.assertEqual(Assignment.objects.filter(status=Assignment.Status.CHECKED_OUT).count(), 2)
        self.assertEqual(AuditRecord.objects.filter(event="assignment.checkout_decided").count(), 2)
        self.assertEqual(Notification.objects.filter(event="checkout_approved").count(), 2)

    def test_group_member_can_depart_while_roommate_remains_occupied(self):
        booking = self.approve_group_booking()
        first = Assignment.objects.get(student=self.organizer)
        second = Assignment.objects.get(student=self.invitee)
        original_bed = second.bed_id
        page = self.queue(self.staff, group=booking.allocation_request.pk)
        self.confirm(self.review(page, first, second))
        AssignmentService.request_checkout(actor=self.organizer.user, assignment=first, requested_checkout_date=self.day)
        page = self.queue(self.manager, "departures", group=booking.allocation_request.pk)
        self.assertContains(self.confirm(self.review(page, first)), "Completed 1 reception")
        first.refresh_from_db()
        second.refresh_from_db()
        self.assertEqual(first.status, Assignment.Status.CHECKED_OUT)
        self.assertEqual(second.status, Assignment.Status.CHECKED_IN)
        self.assertEqual(second.bed_id, original_bed)
        self.assertIsNone(second.actual_check_out)


class ReceptionContentionTests(LifecycleFixtures, TransactionTestCase):
    race = assignment_tests.HousingLifecycleContentionTests.race

    def test_individual_and_bulk_check_in_share_locks(self):
        self.make_lifecycle_fixtures()
        second = make_student("RACE2", self.building.campus, self.year, building=self.building, actor=self.admin)
        first, other = self.reserve(), self.reserve(second)
        mappings = [reviewed_mapping(row) for row in (other, first)]
        results = self.race(
            lambda: AssignmentService.check_in(actor=self.staff, assignment=first),
            lambda: confirm_reception(self.staff, "arrival", mappings, approve_early=False),
        )
        self.assertEqual(results.count("conflict"), 1)
        first.refresh_from_db()
        other.refresh_from_db()
        self.assertEqual(first.status, Assignment.Status.CHECKED_IN)
        self.assertEqual(other.status, Assignment.Status.RESERVED if results[1] == "conflict" else Assignment.Status.CHECKED_IN)
        self.assertEqual(first.bed_id, mappings[1][2])
        self.assertEqual(other.bed_id, mappings[0][2])
