from django.conf import settings
from django.db import models
from django.utils import timezone

from apps.accommodations.models.bed.bed_model import Bed
from apps.accommodations.models.building.building_model import Building
from apps.accommodations.models.room.room_model import Room
from apps.profiles.student.models.student_models import Student
from apps.bookings.models.roommates_models import RoommateGroup


class BookingPeriod(models.Model):
    """The window in which students can apply for rooms in one building."""

    building = models.ForeignKey(
        Building,
        on_delete=models.PROTECT,
        related_name="booking_periods",
    )
    academic_year = models.ForeignKey(
        "profiles.AcademicYear", on_delete=models.PROTECT,
        related_name="booking_periods", null=True, blank=True,
    )
    name = models.CharField(max_length=120)
    opens_at = models.DateTimeField()
    closes_at = models.DateTimeField()

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=models.Q(closes_at__gt=models.F("opens_at")),
                name="booking_period_closes_after_opening",
            ),
        ]

    def __str__(self):
        return self.name

class BookingRequest(models.Model):
    """A student's application for accommodation in a specific room."""

    class Status(models.TextChoices):
        PENDING_ADMIN_REVIEW = (
            "PENDING_ADMIN_REVIEW",
            "Pending administrative review"
        )
        APPROVED = "APPROVED", "Approved"
        REJECTED = "REJECTED", "Rejected"
        CANCELLED = "CANCELLED", "Cancelled"
        EXPIRED = "EXPIRED", "Expired"
        INVALIDATED = "INVALIDATED", "Invalidated"
        AWAITING_STUDENT_CONFIRMATION = (
            "AWAITING_STUDENT_CONFIRMATION",
            "Awaiting student confirmation",
        )

    applicant = models.ForeignKey(
        Student,
        on_delete=models.PROTECT,
        related_name="submitted_booking_requests",
    )
    room = models.ForeignKey(
        Room,
        on_delete=models.PROTECT,
        related_name="booking_requests",
    )
    roommate_group = models.ForeignKey(
        RoommateGroup,
        on_delete=models.PROTECT,
        related_name="booking_requests",
        null=True,
        blank=True,
    )
    planned_check_in = models.DateField()
    status = models.CharField(
        max_length=32,
        choices=Status.choices,
        default=Status.PENDING_ADMIN_REVIEW,
    )
    period = models.ForeignKey(
        BookingPeriod,
        on_delete=models.PROTECT,
        related_name="booking_requests",
    )

    submitted_at = models.DateTimeField(default=timezone.now, editable=False)
    expires_at = models.DateTimeField()

    decided_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="decided_booking_requests",
        null=True,
        blank=True,
    )
    decided_at = models.DateTimeField(null=True, blank=True)
    decision_notes = models.TextField(blank=True)

    # Historical approvals may still be open for explicit reconciliation.
    closed_at = models.DateTimeField(null=True, blank=True)
    closure_reason = models.TextField(blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["applicant"],
                condition=models.Q(closed_at__isnull=True),
                name="booking_one_live_request_per_applicant",
            ),
            models.UniqueConstraint(
                fields=["roommate_group"],
                condition=models.Q(
                    roommate_group__isnull=False,
                    closed_at__isnull=True,
                ),
                name="booking_one_live_request_per_group",
            ),
            models.CheckConstraint(
                condition=models.Q(expires_at__gt=models.F("submitted_at")),
                name="booking_expiry_after_submission",
            ),
        ]

    def __str__(self):
        return f"Booking request {self.pk} for student {self.applicant_id}"
    
class BookingParticipant(models.Model):
    """A student included in the application at the time of submission."""
    
    class ConsentStatus(models.TextChoices):
        PENDING = "PENDING", "Pending"
        ACCEPTED = "ACCEPTED", "Accepted"
        DECLINED = "DECLINED", "Declined"

    consent_status = models.CharField(
        max_length=8,
        choices=ConsentStatus.choices,
        default=ConsentStatus.ACCEPTED,
    )
    responded_at = models.DateTimeField(null=True, blank=True)
    
    booking = models.ForeignKey(
        BookingRequest,
        on_delete=models.PROTECT,
        related_name="participants",
    )
    student = models.ForeignKey(
        Student,
        on_delete=models.PROTECT,
        related_name="booking_participations",
    )

    selected_bed = models.ForeignKey(
        Bed, on_delete=models.PROTECT, related_name="+", null=True, blank=True,
        editable=False,
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["booking", "selected_bed"],
                name="booking_unique_selected_bed",
            ),
            models.UniqueConstraint(
                fields=["booking", "student"],
                name="booking_unique_participant",
            ),
        ]

    def __str__(self):
        return f"Student {self.student_id} on booking {self.booking_id}"

class BookingHold(models.Model):
    """A temporary claim on one bed for a booking participant."""

    class ClosureReason(models.TextChoices):
        RELEASED = "RELEASED", "Released"
        CONSUMED = "CONSUMED", "Converted to an assignment"

    participant = models.ForeignKey(
        BookingParticipant,
        on_delete=models.PROTECT,
        related_name="holds",
    )
    bed = models.ForeignKey(
        Bed,
        on_delete=models.PROTECT,
        related_name="booking_holds",
    )
    acquired_at = models.DateTimeField(default=timezone.now, editable=False)
    closed_at = models.DateTimeField(null=True, blank=True)
    closure_reason = models.CharField(
        max_length=12,
        choices=ClosureReason.choices,
        blank=True,
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["bed"],
                condition=models.Q(closed_at__isnull=True),
                name="booking_one_open_hold_per_bed",
            ),
            models.UniqueConstraint(
                fields=["participant"],
                condition=models.Q(closed_at__isnull=True),
                name="booking_one_open_hold_per_participant",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(closed_at__isnull=True, closure_reason="")
                    | (
                        models.Q(
                            closed_at__isnull=False,
                            closed_at__gte=models.F("acquired_at"),
                        )
                        & ~models.Q(closure_reason="")
                    )
                ),
                name="booking_hold_valid_closure",
            ),
        ]

    def __str__(self):
        return f"Hold for participant {self.participant_id} on bed {self.bed_id}"