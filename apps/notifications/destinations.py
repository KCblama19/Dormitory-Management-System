from django.urls import reverse

from apps.assignments.models import AllocationRequest, Assignment
from apps.assignments.selectors import student_transfer_batches, transfer_batches_visible_to
from apps.bookings.models import BookingRequest
from apps.bookings.selectors import student_bookings
from apps.core.policies.allocation_policy import AllocationPolicy
from apps.core.policies.assignment_policy import AssignmentPolicy
from apps.core.policies.booking_policy import BookingPolicy
from apps.core.policies.base import BasePolicy
from apps.profiles.bulk_import.models import ImportBatch


def destination(actor, notification):
    """Resolve a server-owned target only when the current actor can see it."""
    key = notification.target_id
    kind = notification.content.destination
    if kind == "booking" and BookingPolicy.is_student_account(actor):
        if student_bookings(actor, include_invitations=True).filter(pk=key).exists():
            return reverse("bookings:student_booking_detail", kwargs={"pk": key})
    if kind == "booking_review":
        booking = BookingRequest.objects.filter(pk=key, room__floor__building_id=notification.building_id).first()
        if booking and BookingPolicy.can_review_booking(actor, booking.room.floor.building):
            return reverse("bookings:staff_booking_detail", kwargs={"building_pk": notification.building_id, "pk": key})
    if kind == "allocation":
        allocation = AllocationRequest.objects.select_related("building").filter(
            pk=key, building_id=notification.building_id,
        ).first()
        if allocation and AllocationPolicy.can_view_allocation_requests(actor, allocation.building):
            return reverse("assignments:allocation-request-detail", kwargs={"request_id": key})
    if kind == "assignment":
        record = Assignment.objects.select_related("student", "bed__room__floor__building").filter(pk=key).first()
        if record and AssignmentPolicy.can_view_assignment(actor, record):
            return reverse("assignments:assignment-detail", kwargs={"assignment_id": key})
    if kind == "group_transfer" and BasePolicy.is_student_account(actor):
        if student_transfer_batches(actor).filter(pk=key).exists():
            return reverse("assignments:student-group-transfer-detail", kwargs={"batch_id": key})
    if kind == "transfer_batch" and transfer_batches_visible_to(actor).filter(pk=key).exists():
        return reverse("assignments:transfer-batch-detail", kwargs={"batch_id": key})
    if kind == "import" and BasePolicy.is_global_admin(actor):
        if ImportBatch.objects.filter(pk=key, created_by=actor).exists():
            return reverse("profiles:import-detail", kwargs={"batch_id": key})
    if kind == "profile" and BookingPolicy.is_student_account(actor) and getattr(actor, "student", None):
        return reverse("profiles:student-self")
    return None
