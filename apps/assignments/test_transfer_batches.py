from unittest.mock import patch
from datetime import timedelta

from django.db import IntegrityError, connection
from django.test import TestCase, TransactionTestCase
from django.utils import timezone

from apps.accommodations.models import Floor
from apps.accommodations.services.room_service import RoomService
from apps.assignments import tests as lifecycle_tests
from apps.assignments.models import Assignment, TransferBatch, TransferRequest
from apps.assignments.services.assignment_service import AssignmentService
from apps.assignments.services.transfer_batch_service import TransferBatchService, batch_review_state
from apps.assignments.services.transfer_service import TransferService
from apps.assignments.tests import LifecycleFixtures, allocation_url, make_student
from apps.bookings.models import BookingPeriod
from apps.bookings.services.booking_service import BookingService
from apps.core.exceptions import ConflictError, PermissionDenied, ValidationError


class TransferBatchFixtures(LifecycleFixtures):
    def occupied_roster(self, size=2):
        if size > 2:
            self.floor.max_rooms_per_floor = size
            self.floor.save(update_fields=["max_rooms_per_floor"])
            for _ in range((size - 1) // 2):
                RoomService.create_room(actor=self.admin, floor=self.floor)
        roster = [self.occupied()]
        for index in range(1, size):
            student = make_student(f"BATCH{index}", self.building.campus, self.year,
                                   building=self.building, actor=self.admin)
            roster.append(AssignmentService.check_in(actor=self.staff, assignment=self.reserve(student)))
        return roster

    def destination_beds(self, count):
        floor = Floor.objects.create(building=self.building, floor_number=2, max_rooms_per_floor=count)
        beds = []
        for _ in range((count + 1) // 2):
            room = RoomService.create_room(actor=self.admin, floor=floor)
            beds.extend(room.beds.order_by("position"))
        return beds[:count]

    def schedule(self, sources, beds, **overrides):
        return {
            "selection": {source.pk: bed.pk for source, bed in zip(sources, beds, strict=True)},
            "reason": "Approved relocation", "move_date": self.day, **overrides,
        }

    def submit(self, actor, schedule, *, authorize=False):
        plans = TransferBatchService.review(actor=actor, **schedule)
        return TransferBatchService.submit(
            actor=actor, method=TransferBatch.Method.AUTOMATIC, reviewed_plans=plans,
            authorize=authorize, **schedule,
        )


class TransferBatchTests(TransferBatchFixtures, TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.make_lifecycle_fixtures()

    def test_staff_review_and_manager_approval_preserve_individual_lifecycle(self):
        first, second = sources = self.occupied_roster()
        beds = self.destination_beds(2)
        url = allocation_url("transfer-batch-new")
        self.client.force_login(self.staff)
        values = {
            "sources": [source.pk for source in sources],
            "move_date": self.day, "reason": "Flood repairs", "method": "MANUAL",
            **{f"bed_{source.pk}": bed.pk for source, bed in zip(sources, beds, strict=True)},
        }
        review = self.client.post(url, {**values, "action": "review"})
        self.assertContains(review, "Review exact transfers")
        self.assertFalse(TransferRequest.objects.exists())
        self.assertContains(self.client.post(url, {
            **values, "reason": "Changed scope", "action": "confirm", "review": review.context["signature"],
        }), "roster or schedule changed")
        response = self.client.post(url, {**values, "action": "confirm", "review": review.context["signature"]})
        batch = TransferBatch.objects.get()
        detail = allocation_url("transfer-batch-detail", batch.pk)
        self.assertRedirects(response, detail)
        self.assertEqual(batch.status, TransferBatch.Status.PENDING)
        self.assertFalse(Assignment.objects.filter(transfer_request__batch=batch).exists())
        first_move = batch.transfers.get(source_assignment=first)
        with self.assertRaisesMessage(ConflictError, "from their batch"):
            TransferService.approve_transfer(actor=self.manager, transfer_request=first_move, approved_move_date=self.day)
        self.assertEqual(self.client.post(detail, {"approve": "approve"}).status_code, 403)
        self.client.force_login(self.manager)
        page = self.client.get(detail)
        self.assertContains(page, "0 of 2 transferred")
        self.assertRedirects(self.client.post(detail, {
            "approve": "approve", "snapshot": page.context["form"]["snapshot"].value(),
        }), detail)
        self.assertEqual(dict(Assignment.objects.filter(
            transfer_request__batch=batch, status=Assignment.Status.RESERVED,
        ).values_list("student_id", "bed_id")), {first.student_id: beds[0].pk, second.student_id: beds[1].pk})
        batch.refresh_from_db()
        self.assertEqual(batch.status, TransferBatch.Status.APPROVED)
        TransferService.complete_transfer(actor=self.manager, transfer_request=first_move, move_confirmed=True)
        TransferService.cancel_transfer(actor=self.manager, transfer_request=batch.transfers.get(source_assignment=second),
                                        reason="Remain in the original bed")
        self.assertContains(self.client.get(detail), "1 of 2 transferred")
        second.refresh_from_db()
        self.assertEqual(second.status, Assignment.Status.CHECKED_IN)
        self.assertEqual(Assignment.objects.get(transfer_request=first_move).status, Assignment.Status.CHECKED_IN)

    def test_mixed_scope_duplicate_beds_and_open_individual_transfer_fail(self):
        sources = self.occupied_roster()
        beds = self.destination_beds(2)
        with self.assertRaisesMessage(ValidationError, "different destination bed"):
            TransferBatchService.review(actor=self.manager, **self.schedule(sources, [beds[0], beds[0]]))
        cross_campus = self.transfer_target(cross_campus=True)
        foreign = self.schedule(sources, [beds[0], cross_campus], authorize_placement=True)
        with self.assertRaises(PermissionDenied):
            TransferBatchService.review(actor=self.manager, **foreign)
        TransferService.request_transfer(
            actor=self.staff, source_assignment=sources[0], destination_bed=beds[0], reason="Individual relocation",
            requested_move_date=self.day,
        )
        with self.assertRaisesMessage(ConflictError, "already has an open transfer"):
            TransferBatchService.review(actor=self.manager, **self.schedule(sources, beds))
        self.assertFalse(TransferBatch.objects.exists())

    def test_admin_cross_campus_and_same_building_share_one_exact_batch(self):
        sources = self.occupied_roster()
        beds = [self.destination_beds(2)[0], self.transfer_target(cross_campus=True)]
        original = sources[1].student.current_building_placement
        batch = self.submit(self.admin, self.schedule(sources, beds, authorize_placement=True), authorize=True)
        self.assertEqual(batch.status, TransferBatch.Status.APPROVED)
        self.assertEqual(sources[1].student.current_building_placement, original)
        self.assertEqual(set(batch.transfers.values_list("destination_bed_id", flat=True)), {bed.pk for bed in beds})
        self.assertEqual(
            Assignment.objects.filter(pk__in=[source.pk for source in sources], status="CHECKED_IN").count(), 2,
        )

    def test_later_reservation_failure_rolls_back_every_batch_record(self):
        sources = self.occupied_roster()
        beds = self.destination_beds(2)
        schedule = self.schedule(sources, beds)
        original_save = Assignment.save

        def reject_second(record, *args, **kwargs):
            if record.transfer_request_id and record.bed_id == beds[1].pk:
                raise IntegrityError("Fixture reservation failure")
            return original_save(record, *args, **kwargs)

        with patch.object(Assignment, "save", reject_second):
            with self.assertRaisesMessage(ConflictError, "could not be reserved"):
                self.submit(self.manager, schedule, authorize=True)
        self.assertFalse(TransferBatch.objects.exists())
        self.assertFalse(TransferRequest.objects.exists())

        pending = self.submit(self.staff, schedule)
        reviewed = batch_review_state(pending, list(pending.transfers.all()))
        with patch.object(Assignment, "save", reject_second):
            with self.assertRaisesMessage(ConflictError, "could not be reserved"):
                TransferBatchService.decide(actor=self.manager, batch_id=pending.pk, reviewed=reviewed, approve=True)
        pending.refresh_from_db()
        self.assertEqual(pending.status, TransferBatch.Status.PENDING)
        self.assertEqual(set(pending.transfers.values_list("status", flat=True)), {TransferRequest.Status.PENDING})
        self.assertFalse(Assignment.objects.filter(transfer_request__batch=pending).exists())

    def test_booking_hold_and_later_ineligibility_block_the_entire_batch(self):
        sources = self.occupied_roster()
        beds = self.destination_beds(2)
        schedule = self.schedule(sources, beds)
        student = make_student("BATCHBOOK", self.building.campus, self.year, building=self.building, actor=self.admin)
        now = timezone.now()
        period = BookingPeriod.objects.create(
            building=self.building, name="Fictional period",
            opens_at=now - timedelta(hours=1), closes_at=now + timedelta(days=1),
        )
        booking = BookingService.submit_solo(
            actor=student.user, room_id=beds[1].room_id, period_id=period.pk,
            planned_check_in=self.day, bed_id=beds[1].pk,
        )
        with self.assertRaisesMessage(ConflictError, "held for a booking"):
            TransferBatchService.review(actor=self.manager, **schedule)
        BookingService.reject_solo(actor=self.manager, booking_id=booking.pk)
        batch = self.submit(self.staff, schedule)
        student = sources[1].student
        student.eligibility_status = student.EligibilityStatus.INELIGIBLE
        student.save(update_fields=["eligibility_status"])
        reviewed = batch_review_state(batch, list(batch.transfers.all()))
        with self.assertRaises(ConflictError):
            TransferBatchService.decide(actor=self.manager, batch_id=batch.pk, reviewed=reviewed, approve=True)
        self.assertFalse(Assignment.objects.filter(transfer_request__batch=batch).exists())

    def test_changed_pending_mapping_requires_fresh_batch_review(self):
        sources = self.occupied_roster()
        beds = self.destination_beds(3)
        batch = self.submit(self.staff, self.schedule(sources, beds[:2]))
        reviewed = batch_review_state(batch, list(batch.transfers.all()))
        batch.transfers.filter(source_assignment=sources[1]).update(destination_bed=beds[2])
        with self.assertRaisesMessage(ConflictError, "batch changed"):
            TransferBatchService.decide(
                actor=self.manager, batch_id=batch.pk, reviewed=reviewed, approve=True,
            )
        self.assertFalse(Assignment.objects.filter(transfer_request__batch=batch).exists())

    def test_realistic_thirty_person_batch_reserves_all_exact_beds(self):
        sources = self.occupied_roster(30)
        beds = self.destination_beds(30)
        batch = self.submit(self.manager, self.schedule(sources, beds), authorize=True)
        self.assertEqual(batch.transfers.count(), 30)
        self.assertEqual(dict(Assignment.objects.filter(
            transfer_request__batch=batch, status=Assignment.Status.RESERVED,
        ).values_list("student_id", "bed_id")), {
            source.student_id: bed.pk for source, bed in zip(sources, beds, strict=True)
        })


class TransferBatchContentionTests(TransferBatchFixtures, TransactionTestCase):
    race = lifecycle_tests.HousingLifecycleContentionTests.race

    def setUp(self):
        self.assertEqual(connection.vendor, "postgresql")
        self.make_lifecycle_fixtures()

    def test_overlapping_bulk_transfers_contend_for_one_roster(self):
        sources = self.occupied_roster()
        beds = self.destination_beds(2)
        left = self.schedule(sources, beds)
        right = self.schedule(list(reversed(sources)), beds)
        plans = TransferBatchService.review(actor=self.manager, **left)

        def submit(schedule):
            return TransferBatchService.submit(
                actor=self.manager, method=TransferBatch.Method.AUTOMATIC, reviewed_plans=plans,
                authorize=True, **schedule,
            )

        results = self.race(lambda: submit(left), lambda: submit(right))
        self.assertEqual(results.count("conflict"), 1)
        self.assertEqual(TransferBatch.objects.count(), 1)
        self.assertEqual(Assignment.objects.filter(transfer_request__batch__isnull=False).count(), 2)

    def test_bulk_and_individual_transfers_contend_for_one_destination(self):
        sources = self.occupied_roster(4)
        beds = self.destination_beds(2)
        schedule = self.schedule(sources[:2], beds)
        plans = TransferBatchService.review(actor=self.manager, **schedule)
        results = self.race(
            lambda: TransferBatchService.submit(
                actor=self.manager, method=TransferBatch.Method.AUTOMATIC, reviewed_plans=plans,
                authorize=True, **schedule,
            ),
            lambda: TransferService.authorize_transfer(
                actor=self.manager, source_assignment=sources[2], destination_bed=beds[0],
                reason="Individual move", requested_move_date=self.day,
            ),
        )
        self.assertEqual(results.count("conflict"), 1)
        self.assertEqual(Assignment.objects.filter(bed=beds[0], status="RESERVED").count(), 1)
        self.assertEqual(TransferBatch.objects.count(), int(results[0] != "conflict"))
