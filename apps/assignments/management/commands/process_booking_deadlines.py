from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from dorm_system.apps.bookings.models.booking_models import BookingRequest
from apps.bookings.services.booking_service import BookingService
from apps.core.exceptions import DomainError


class Command(BaseCommand):
    help = "Expire due booking requests and release their accommodation holds."

    def handle(self, *args, **options):
        cutoff = timezone.now()
        due_ids = (
            BookingRequest.objects.filter(
                closed_at__isnull=True,
                expires_at__lte=cutoff,
                status__in=(
                    BookingRequest.Status.PENDING_ADMIN_REVIEW,
                    BookingRequest.Status.APPROVED,
                    BookingRequest.Status.AWAITING_STUDENT_CONFIRMATION,
                ),
            )
            .order_by("expires_at", "pk")
            .values_list("pk", flat=True)
        )

        expired = 0
        skipped = 0
        failed = 0

        # The service opens one transaction per booking and rechecks the
        # deadline and status after acquiring the relevant locks.
        for booking_id in due_ids.iterator(chunk_size=200):
            try:
                if BookingService.expire_solo(booking_id=booking_id):
                    expired += 1
                else:
                    skipped += 1
            except DomainError as exc:
                failed += 1
                self.stderr.write(f"Booking {booking_id} [{exc.code}] {exc}")

        summary = f"Expired {expired}, skipped {skipped}, failed {failed}."
        if failed:
            raise CommandError(summary)

        self.stdout.write(self.style.SUCCESS(summary))