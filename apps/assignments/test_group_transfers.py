from unittest.mock import patch

from django.db import IntegrityError, connection, transaction
from django.db.migrations.executor import MigrationExecutor
from django.test import TestCase, TransactionTestCase

from apps.accommodations.models import Bed
from apps.assignments import tests as lifecycle_tests
from apps.assignments.models import Assignment, TransferBatch, TransferConsent, TransferRequest
from apps.assignments.services.allocation_service import AllocationService
from apps.assignments.services.assignment_service import AssignmentService
from apps.assignments.services.group_transfer_service import StudentGroupTransferService
from apps.assignments.services.transfer_batch_service import TransferBatchService, batch_review_state, consent_review_state
from apps.assignments.services.transfer_service import TransferService
from apps.assignments.test_transfer_batches import TransferBatchFixtures
from apps.assignments.tests import allocation_url, make_student
from apps.bookings.services.roommate_group_service import save_roommate_group
from apps.core.exceptions import ConflictError, NotFoundError, PermissionDenied, ValidationError


class GroupTransferFixtures(TransferBatchFixtures):
    def group_setup(self):
        self.sources = self.occupied_roster()
        self.beds = self.destination_beds(4)[:2]
        self.group = save_roommate_group(
            actor=self.student.user, name="Fictional roommates",
            roommate_numbers={self.sources[1].student.student_id},
        )
        self.organizer = self.sources[0].student.user
        self.roommate = self.sources[1].student.user
        self.mapping = self.schedule(self.sources, self.beds)

    def invite(self):
        options = {"actor": self.organizer, "group_id": self.group.pk, **self.mapping}
        plans = StudentGroupTransferService.review(**options)
        return StudentGroupTransferService.submit(
            method=TransferBatch.Method.MANUAL, reviewed_plans=plans, **options,
        )

    def consent(self, batch, actor, decision="accept", reviewed=None):
        if reviewed is None:
            batch.refresh_from_db()
            reviewed = consent_review_state(batch, list(batch.consents.all()))
        return StudentGroupTransferService.respond(
            actor=actor, batch_id=batch.pk, reviewed=reviewed, decision=decision,
        )


class GroupTransferTests(GroupTransferFixtures, TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.make_lifecycle_fixtures()

    def setUp(self):
        self.group_setup()

    def test_student_creates_exact_invitations_and_each_participant_responds_for_self(self):
        stranger = make_student("UNRELATED", self.building.campus, self.year,
                                building=self.building, actor=self.admin)
        spare = Bed.objects.exclude(room_id=self.beds[0].room_id).filter(room__floor__floor_number=2).first()
        AllocationService.finalize_selected_allocation(
            actor=self.manager, strategy="MANUAL", selected_beds_by_student={stranger.pk: spare.pk},
            students=[stranger], building=self.building, expected_check_in=self.day, check_in_deadline=self.day,
            expected_check_out=None, grace_period_days=0, allow_partial=False, notes="Independent stay",
        )
        unrelated = AssignmentService.check_in(actor=self.staff, assignment=Assignment.objects.get(student=stranger))
        url = allocation_url("student-group-transfer-new", self.group.pk)
        self.client.force_login(stranger.user)
        self.assertEqual(self.client.get(url).status_code, 404)
        self.client.force_login(self.organizer)
        self.assertNotContains(self.client.get(url), stranger.full_name)

        values = {
            "sources": [source.pk for source in self.sources],
            "move_date": self.day, "reason": "Keep our room together", "method": "MANUAL",
            **{f"bed_{source.pk}": bed.pk for source, bed in zip(self.sources, self.beds, strict=True)},
        }
        invalid = self.client.post(url, {
            **values, "sources": [self.sources[0].pk, unrelated.pk], "action": "accommodation",
        })
        self.assertContains(invalid, "Some selected assignments are unavailable")
        review = self.client.post(url, {**values, "action": "review"})
        self.assertContains(review, "Request roommate consent")
        response = self.client.post(url, {**values, "action": "confirm", "review": review.context["signature"]})
        batch = TransferBatch.objects.get()
        detail = allocation_url("student-group-transfer-detail", batch.pk)
        self.assertRedirects(response, detail)
        self.assertEqual(batch.status, TransferBatch.Status.AWAITING_CONSENT)
        self.assertEqual(batch.consents.count(), 2)
        self.assertFalse(TransferRequest.objects.exists())
        self.assertFalse(Assignment.objects.filter(transfer_request__isnull=False).exists())
        self.assertRedirects(self.client.post(url, {**values, "action": "confirm", "review": review.context["signature"]}), detail)
        self.assertEqual(TransferBatch.objects.count(), 1)
        self.client.force_login(stranger.user)
        self.assertEqual(self.client.get(detail).status_code, 404)
        self.client.force_login(self.organizer)
        snapshot = self.client.get(detail).context["form"]["snapshot"].value()
        self.client.force_login(self.roommate)
        self.assertContains(self.client.post(detail, {"snapshot": snapshot, "decision": "accept"}),
                            "review the exact destinations again")
        self.assertEqual(batch.consents.filter(status=TransferConsent.Status.ACCEPTED).count(), 0)
        self.client.force_login(self.organizer)
        self.assertRedirects(self.client.post(detail, {"snapshot": snapshot, "decision": "accept"}), detail)
        self.assertEqual(batch.consents.get(source=self.sources[0]).status, TransferConsent.Status.ACCEPTED)
        self.assertEqual(batch.consents.get(source=self.sources[1]).status, TransferConsent.Status.PENDING)
        self.assertFalse(TransferRequest.objects.exists())

    def test_unanimity_allows_atomic_review_and_individual_moves(self):
        batch = self.invite()
        self.client.force_login(self.manager)
        queue = allocation_url("transfer-batch-detail", batch.pk)
        self.assertEqual(self.client.get(queue).status_code, 404)
        self.consent(batch, self.organizer)
        self.assertFalse(TransferRequest.objects.exists())
        self.consent(batch, self.roommate)
        batch.refresh_from_db()
        self.assertEqual(batch.status, TransferBatch.Status.PENDING)
        self.assertEqual(batch.transfers.count(), 2)
        self.assertFalse(Assignment.objects.filter(transfer_request__batch=batch).exists())
        self.client.force_login(self.staff)
        self.assertEqual(self.client.post(queue, {"approve": "approve"}).status_code, 403)
        self.client.force_login(self.manager)
        form = self.client.get(queue).context["form"]
        self.assertRedirects(self.client.post(queue, {"approve": "approve", "snapshot": form["snapshot"].value()}), queue)
        transfers = {transfer.source_assignment_id: transfer for transfer in batch.transfers.all()}
        self.assertEqual({transfer.destination_assignment.bed_id for transfer in transfers.values()},
                         {bed.pk for bed in self.beds})
        first, second = [transfers[source.pk] for source in self.sources]
        TransferService.complete_transfer(actor=self.manager, transfer_request=first, move_confirmed=True)
        TransferService.cancel_transfer(actor=self.manager, transfer_request=second, reason="Roommate remains in original stay")
        self.assertEqual(Assignment.objects.get(transfer_request=first).status, Assignment.Status.CHECKED_IN)
        self.assertEqual(Assignment.objects.get(transfer_request=second).status, Assignment.Status.CANCELLED)
        self.assertContains(self.client.get(queue), "1 of 2 transferred")

    def test_decline_and_preapproval_withdrawal_close_the_original_group(self):
        batch = self.invite()
        self.consent(batch, self.roommate, decision="decline")
        batch.refresh_from_db()
        self.assertEqual(batch.status, TransferBatch.Status.CONSENT_CLOSED)
        self.assertFalse(TransferRequest.objects.exists())
        with self.assertRaises(ConflictError):
            self.consent(batch, self.organizer)

        batch = self.invite()
        self.consent(batch, self.roommate)
        self.consent(batch, self.organizer)
        self.consent(batch, self.roommate, decision="withdraw")
        batch.refresh_from_db()
        self.assertEqual(batch.status, TransferBatch.Status.CONSENT_CLOSED)
        self.assertEqual(set(batch.transfers.values_list("status", flat=True)), {TransferRequest.Status.CANCELLED})
        self.assertFalse(Assignment.objects.filter(transfer_request__batch=batch).exists())

    def test_invitation_does_not_block_individual_transfer_and_later_conflict_stops_group(self):
        batch = self.invite()
        self.consent(batch, self.roommate)
        individual = TransferService.request_transfer(
            actor=self.organizer, source_assignment=self.sources[0], destination_bed=self.beds[0],
            reason="Use individual workflow", requested_move_date=self.day,
        )
        self.assertIsNone(individual.batch_id)
        with self.assertRaisesMessage(ConflictError, "open transfer"):
            self.consent(batch, self.organizer)
        batch.refresh_from_db()
        self.assertEqual(batch.status, TransferBatch.Status.AWAITING_CONSENT)
        self.assertFalse(batch.transfers.exists())

    def test_split_rooms_forged_consent_and_roster_change_fail(self):
        other_bed = Bed.objects.exclude(room_id=self.beds[0].room_id).filter(room__floor__floor_number=2).first()
        split = self.schedule(self.sources, [self.beds[0], other_bed])
        with self.assertRaisesMessage(ValidationError, "same room"):
            StudentGroupTransferService.review(actor=self.organizer, group_id=self.group.pk, **split)
        Bed.objects.filter(pk=self.beds[1].pk).update(status=Bed.Status.MAINTENANCE)
        with self.assertRaisesMessage(ConflictError, "unavailable"):
            StudentGroupTransferService.review(actor=self.organizer, group_id=self.group.pk, **self.mapping)
        self.assertFalse(TransferBatch.objects.exists())
        Bed.objects.filter(pk=self.beds[1].pk).update(status=Bed.Status.AVAILABLE)
        batch = self.invite()
        original = consent_review_state(batch, list(batch.consents.all()))
        with self.assertRaises(ConflictError):
            self.consent(batch, self.organizer, reviewed=[*original[:-1], []])
        newcomer = make_student("ROOMNEW", self.building.campus, self.year, building=self.building, actor=self.admin)
        with self.assertRaises(NotFoundError):
            self.consent(batch, newcomer.user)
        save_roommate_group(actor=self.organizer, name=self.group.name, group_id=self.group.pk,
                            roommate_numbers={newcomer.student_id})
        with self.assertRaisesMessage(ConflictError, "roommate roster changed"):
            self.consent(batch, self.organizer)
        self.assertEqual(batch.consents.filter(status=TransferConsent.Status.ACCEPTED).count(), 0)

    def test_administrative_group_requires_one_room_but_no_student_consent(self):
        cross = self.transfer_target(cross_campus=True).room
        schedule = self.schedule(self.sources, list(cross.beds.order_by("position")), authorize_placement=True)
        with self.assertRaises(PermissionDenied):
            TransferBatchService.review(actor=self.manager, kind=TransferBatch.Kind.GROUP, **schedule)
        schedule["kind"] = TransferBatch.Kind.GROUP
        batch = self.submit(self.admin, schedule, authorize=True)
        self.assertEqual(batch.status, TransferBatch.Status.APPROVED)
        self.assertEqual(batch.kind, TransferBatch.Kind.GROUP)
        self.assertFalse(batch.consents.exists())
        self.assertEqual(batch.transfers.count(), 2)
        self.assertTrue(all(source.student.current_building_placement.building == self.building for source in self.sources))

    def test_existing_consent_cannot_be_reused_after_material_change(self):
        batch = self.invite()
        self.consent(batch, self.organizer)
        TransferBatch.objects.filter(pk=batch.pk).update(reason="A different relocation")
        with self.assertRaisesMessage(ConflictError, "changed after a roommate consented"):
            self.consent(batch, self.roommate)
        self.assertEqual(batch.consents.get(source=self.sources[1]).status, TransferConsent.Status.PENDING)
        self.assertFalse(batch.transfers.exists())

    def test_later_group_reservation_failure_rolls_back_approval(self):
        batch = self.invite()
        self.consent(batch, self.organizer)
        self.consent(batch, self.roommate)
        batch.refresh_from_db()
        reviewed = batch_review_state(batch, list(batch.transfers.all()))
        last = batch.transfers.order_by("source_assignment_id").last()
        save = Assignment.save

        def reject_last(record, *args, **kwargs):
            if record.transfer_request_id == last.pk:
                raise IntegrityError("Fixture group reservation failure")
            return save(record, *args, **kwargs)

        with patch.object(Assignment, "save", reject_last), self.assertRaises(ConflictError):
            TransferBatchService.decide(actor=self.manager, batch_id=batch.pk, reviewed=reviewed, approve=True)
        batch.refresh_from_db()
        self.assertEqual(batch.status, TransferBatch.Status.PENDING)
        self.assertEqual(batch.consents.filter(status=TransferConsent.Status.ACCEPTED).count(), 2)
        self.assertFalse(Assignment.objects.filter(transfer_request__batch=batch).exists())


class GroupTransferContentionTests(GroupTransferFixtures, TransactionTestCase):
    race = lifecycle_tests.HousingLifecycleContentionTests.race

    def setUp(self):
        self.assertEqual(connection.vendor, "postgresql")
        self.make_lifecycle_fixtures()
        self.group_setup()

    def test_concurrent_consent_promotes_one_exact_pending_group(self):
        batch = self.invite()
        snapshot = consent_review_state(batch, list(batch.consents.all()))
        results = self.race(
            lambda: self.consent(batch, self.roommate, reviewed=snapshot),
            lambda: self.consent(batch, self.organizer, reviewed=snapshot),
        )
        self.assertNotIn("conflict", results)
        batch.refresh_from_db()
        self.assertEqual(batch.status, TransferBatch.Status.PENDING)
        self.assertEqual(batch.transfers.count(), 2)
        self.assertFalse(Assignment.objects.filter(transfer_request__batch=batch).exists())

    def test_last_consent_and_individual_authorization_serialize(self):
        batch = self.invite()
        self.consent(batch, self.roommate)
        snapshot = consent_review_state(batch, list(batch.consents.all()))
        results = self.race(
            lambda: self.consent(batch, self.organizer, reviewed=snapshot),
            lambda: TransferService.authorize_transfer(
                actor=self.manager, source_assignment=self.sources[0], destination_bed=self.beds[0],
                reason="Independent transfer", requested_move_date=self.day,
            ),
        )
        self.assertEqual(results.count("conflict"), 1)
        self.assertFalse(Assignment.objects.filter(transfer_request__batch=batch).exists())

    def test_group_schema_replay_preserves_existing_bulk_transfers(self):
        batch = self.submit(self.manager, self.mapping, authorize=True)
        earlier = ("assignments", "0005_transfer_batch")
        current = ("assignments", "0006_roommate_transfer_consent")
        source_to_bed = dict(batch.transfers.values_list("source_assignment_id", "destination_bed_id"))
        with transaction.atomic():
            MigrationExecutor(connection).migrate([earlier])
            self.assertEqual(dict(batch.transfers.values_list("source_assignment_id", "destination_bed_id")), source_to_bed)
            MigrationExecutor(connection).migrate([current])
            batch.refresh_from_db()
            self.assertEqual(batch.kind, TransferBatch.Kind.BULK)
            self.assertEqual(batch.status, TransferBatch.Status.APPROVED)
            self.assertFalse(batch.consents.exists())
            self.assertEqual(dict(batch.transfers.values_list("source_assignment_id", "destination_bed_id")), source_to_bed)
            transaction.set_rollback(True)
