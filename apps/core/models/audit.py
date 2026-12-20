from django.core.serializers.json import DjangoJSONEncoder
from django.db import models


class AuditQuerySet(models.QuerySet):
    def update(self, **kwargs):
        raise TypeError("Audit records are read-only.")

    def delete(self):
        raise TypeError("Audit records are read-only.")


class AuditRecord(models.Model):
    """A committed domain event, with references independent of live objects."""

    recorded_at = models.DateTimeField(auto_now_add=True)
    event = models.CharField(max_length=80)
    resource_type = models.CharField(max_length=60)
    reference = models.CharField(max_length=64)
    actor_reference = models.CharField(max_length=64, blank=True, db_index=True)
    actor_name = models.CharField(max_length=150, blank=True)
    actor_role = models.CharField(max_length=32)
    building_reference = models.CharField(max_length=64, blank=True)
    campus_reference = models.CharField(max_length=64, blank=True)
    context = models.JSONField(default=dict, encoder=DjangoJSONEncoder, blank=True)

    objects = AuditQuerySet.as_manager()

    class Meta:
        ordering = ("-recorded_at", "-pk")
        default_permissions = ()
        indexes = [
            models.Index(fields=["-recorded_at", "-id"]),
            models.Index(fields=["event", "-recorded_at", "-id"]),
            models.Index(fields=["resource_type", "reference"]),
            models.Index(fields=["actor_role", "-recorded_at"]),
            models.Index(fields=["building_reference", "-recorded_at"]),
            models.Index(fields=["campus_reference", "-recorded_at"]),
        ]

    def save(self, *args, **kwargs):
        if not self._state.adding or self.pk is not None:
            raise TypeError("Audit records are read-only.")
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise TypeError("Audit records are read-only.")
