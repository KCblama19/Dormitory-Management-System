import uuid

from django.conf import settings
from django.db import models
from django.db.models import Q

from apps.core.abstract_models.timestamp_models import TimeStampModel


class TransferBatch(TimeStampModel):
    class Status(models.TextChoices):
        PENDING = "PENDING", "Pending review"
        APPROVED = "APPROVED", "Authorized"
        REJECTED = "REJECTED", "Rejected"

    class Method(models.TextChoices):
        AUTOMATIC = "AUTOMATIC", "Automatic"
        RECOMMENDED = "RECOMMENDED", "Recommended"
        MANUAL = "MANUAL", "Manual"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.PENDING)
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
                condition=Q(status="PENDING", decided_at__isnull=True, decided_by__isnull=True)
                | Q(status__in=["APPROVED", "REJECTED"], decided_at__isnull=False, decided_by__isnull=False),
                name="transfer_batch_decision_pair",
            ),
            models.CheckConstraint(condition=Q(reason__gt=""), name="transfer_batch_reason_not_empty"),
        ]
