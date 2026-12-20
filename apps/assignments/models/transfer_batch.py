import uuid

from django.conf import settings
from django.db import models
from django.db.models import Q

from apps.core.abstract_models.timestamp_models import TimeStampModel


class TransferBatch(TimeStampModel):
    class Status(models.TextChoices):
        AWAITING_CONSENT = "AWAITING_CONSENT", "Awaiting roommate consent"
        CONSENT_CLOSED = "CONSENT_CLOSED", "Roommate participation closed"
        PENDING = "PENDING", "Pending review"
        APPROVED = "APPROVED", "Authorized"
        REJECTED = "REJECTED", "Rejected"

    class Method(models.TextChoices):
        AUTOMATIC = "AUTOMATIC", "Automatic"
        RECOMMENDED = "RECOMMENDED", "Recommended"
        MANUAL = "MANUAL", "Manual"

    class Kind(models.TextChoices):
        BULK = "BULK", "Bulk transfer"
        GROUP = "GROUP", "Roommate group transfer"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    kind = models.CharField(max_length=8, choices=Kind.choices, default=Kind.BULK)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PENDING)
    roommate_group = models.ForeignKey(
        "bookings.RoommateGroup", on_delete=models.PROTECT, null=True, blank=True,
        related_name="transfers", editable=False,
    )
    method = models.CharField(max_length=12, choices=Method.choices)
    move_date = models.DateField()
    reason = models.TextField()
    initiated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="initiated_transfer_batches",
    )
    decided_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT,
        null=True, blank=True, related_name="decided_transfer_batches",
    )
    decided_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ("-created_at", "pk")
        constraints = [
            models.CheckConstraint(
                condition=Q(
                    status__in=["PENDING", "AWAITING_CONSENT", "CONSENT_CLOSED"],
                    decided_at__isnull=True, decided_by__isnull=True,
                )
                | Q(status__in=["APPROVED", "REJECTED"], decided_at__isnull=False, decided_by__isnull=False),
                name="transfer_batch_decision_pair",
            ),
            models.CheckConstraint(condition=Q(reason__gt=""), name="transfer_batch_reason_not_empty"),
            models.CheckConstraint(
                condition=Q(roommate_group__isnull=True) | Q(kind="GROUP"),
                name="transfer_batch_roommate_kind",
            ),
            models.CheckConstraint(
                condition=~Q(status__in=["AWAITING_CONSENT", "CONSENT_CLOSED"]) | Q(roommate_group__isnull=False),
                name="transfer_batch_consent_roster",
            ),
        ]


class TransferConsent(TimeStampModel):
    """One student's choice for an immutable group source and destination pair."""

    class Status(models.TextChoices):
        PENDING = "PENDING", "Awaiting consent"
        ACCEPTED = "ACCEPTED", "Accepted"
        DECLINED = "DECLINED", "Declined"
        WITHDRAWN = "WITHDRAWN", "Withdrawn"

    batch = models.ForeignKey(TransferBatch, on_delete=models.PROTECT, related_name="consents")
    source = models.ForeignKey("assignments.Assignment", on_delete=models.PROTECT, related_name="group_transfer_consents")
    bed = models.ForeignKey("accommodations.Bed", on_delete=models.PROTECT, related_name="+")
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.PENDING)
    responded_at = models.DateTimeField(null=True, blank=True)
    review_digest = models.CharField(max_length=64, blank=True, default="", editable=False)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["batch", "source"], name="transfer_consent_unique_source"),
            models.UniqueConstraint(fields=["batch", "bed"], name="transfer_consent_unique_bed"),
            models.CheckConstraint(
                condition=Q(status="PENDING", responded_at__isnull=True)
                | Q(status__in=["ACCEPTED", "DECLINED", "WITHDRAWN"], responded_at__isnull=False),
                name="transfer_consent_response_pair",
            ),
            models.CheckConstraint(
                condition=~Q(status="ACCEPTED") | Q(review_digest__gt=""),
                name="transfer_consent_review_required",
            ),
        ]
