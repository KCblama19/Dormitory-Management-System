from django.core.management.base import BaseCommand
from django.db import connection
from django.db.models import Exists, OuterRef

from apps.bookings.models import BookingHold, BookingParticipant, BookingPeriod, BookingRequest


class Command(BaseCommand):
    help = "Report aggregate booking reconciliation counts without modifying records."

    def handle(self, *args, **options):
        open_bookings = BookingRequest.objects.filter(closed_at__isnull=True)
        if "selected_bed_id" in self.columns(BookingParticipant):
            unselected = BookingParticipant.objects.filter(
                booking_id=OuterRef("pk"), selected_bed__isnull=True,
            )
            selected = BookingParticipant.objects.filter(
                booking_id=OuterRef("pk"), selected_bed__isnull=False,
            )
            open_bookings = open_bookings.filter(Exists(unselected) | ~Exists(selected))

        holds = BookingHold.objects.filter(
            participant__booking_id=OuterRef("pk"), closed_at__isnull=True,
        )
        approved = open_bookings.filter(status=BookingRequest.Status.APPROVED)
        counts = {
            "Unclassified periods": (
                BookingPeriod.objects.filter(academic_year__isnull=True).count()
                if "academic_year_id" in self.columns(BookingPeriod)
                else BookingPeriod.objects.count()
            ),
            "Legacy group bookings awaiting consent": open_bookings.filter(
                status=BookingRequest.Status.AWAITING_STUDENT_CONFIRMATION,
            ).count(),
            "Legacy bookings awaiting approval": open_bookings.filter(
                status=BookingRequest.Status.PENDING_ADMIN_REVIEW,
            ).count(),
            "Open legacy approvals with holds": approved.filter(Exists(holds)).count(),
            "Open legacy approvals without holds": approved.filter(~Exists(holds)).count(),
        }
        for label, count in counts.items():
            self.stdout.write(f"{label}: {count}")

    @staticmethod
    def columns(model):
        with connection.cursor() as cursor:
            return {
                column.name for column in connection.introspection.get_table_description(
                    cursor, model._meta.db_table,
                )
            }
