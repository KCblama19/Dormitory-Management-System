from django.conf import settings
from django.db import models
from django.db.models import Q

from .events import EVENTS


class Notification(models.Model):
    class Audience(models.TextChoices):
        PERSONAL = "personal"
        OPERATIONS = "operations"
        MANAGERS = "managers"
        ADMIN = "admin"

    recipient = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    building = models.ForeignKey("accommodations.Building", on_delete=models.CASCADE, null=True)
    audience = models.CharField(max_length=12, choices=Audience.choices)
    event = models.CharField(max_length=40)
    event_key = models.CharField(max_length=100)
    target_id = models.CharField(max_length=36, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    read_at = models.DateTimeField(null=True)

    class Meta:
        ordering = ("-created_at", "-pk")
        constraints = [
            models.UniqueConstraint(fields=("recipient", "event", "event_key"), name="notice_recipient_event_unique"),
        ]
        indexes = [
            models.Index(fields=("recipient", "-created_at", "-id"), name="notice_history_idx"),
            models.Index(fields=("recipient", "-created_at", "-id"), condition=Q(read_at__isnull=True),
                         name="notice_unread_idx"),
        ]

    @property
    def content(self):
        return EVENTS[self.event]
