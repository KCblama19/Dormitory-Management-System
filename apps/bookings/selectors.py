"""Read-only inventory for dated student booking discovery."""

from zoneinfo import ZoneInfo

from django.db.models import Count, Exists, OuterRef, Q, Subquery
from django.utils import timezone

from apps.accommodations.models import Bed, Building, Floor, Room
from apps.assignments.services.commitment_queries import (
    active_housing_assignments,
    exclude_committed_beds,
    open_booking_holds,
)
from apps.bookings.models import BookingParticipant, BookingPeriod, BookingRequest
from apps.profiles.student.models.student_models import Student


def open_periods(now):
    return BookingPeriod.objects.filter(opens_at__lte=now, closes_at__gt=now)


def _available_beds():
    return exclude_committed_beds(Bed.objects.filter(status=Bed.Status.AVAILABLE))


def discovery_buildings(rooms):
    """Roll up operational and uncommitted places across the compatible room set."""
    room_ids = rooms.order_by().values("pk")
    operational = Q(floors__rooms__beds__status=Bed.Status.AVAILABLE)
    return (
        Building.objects.filter(floors__rooms__in=room_ids)
        .select_related("campus")
        .annotate(
            compatible_rooms=Count("floors__rooms", distinct=True),
            operational_places=Count("floors__rooms__beds", filter=operational),
            available_places=Count("floors__rooms__beds", filter=Q(floors__rooms__beds__in=_available_beds())),
        )
        .order_by("campus__name", "name", "pk")
    )


def discover_rooms(*, students, check_in, now, building_search=""):
    """Find compatible rooms without acquiring locks or promising capacity."""
    if not students or check_in is None:
        return Room.objects.none()

    campuses = None
    genders = set()
    populations = set()
    for student in students:
        if (
            not student.user.is_active
            or student.user.accountStatus != "ACTIVE"
            or student.user.account_type != "STUDENT"
            or student.admission_status != Student.AdmissionStatus.ACCEPTED
            or student.eligibility_status != Student.EligibilityStatus.ELIGIBLE
            or not student.nationality.code
        ):
            return Room.objects.none()

        genders.add(student.gender.code)
        populations.add(
            Building.StudentPopulation.CHINESE
            if student.nationality.code == "CN"
            else Building.StudentPopulation.INTERNATIONAL
        )
        placements = student.campus_assignments.covering_date(check_in).order_by()
        covered = {
            pk
            for pk, zone in placements.values_list("campus_id", "campus__timezone")
            if check_in >= timezone.localdate(now, ZoneInfo(zone))
        }
        campuses = covered if campuses is None else campuses & covered

    if not campuses or len(genders) != 1 or len(populations) != 1:
        return Room.objects.none()

    gender = genders.pop()
    if gender not in {"M", "F"}:
        return Room.objects.none()

    building_gender, incompatible_floor = (
        (Building.GenderPolicy.MALE_ONLY, Floor.GenderConfiguration.FEMALE)
        if gender == "M"
        else (Building.GenderPolicy.FEMALE_ONLY, Floor.GenderConfiguration.MALE)
    )
    other_assignments = active_housing_assignments().filter(
        bed__room_id=OuterRef("pk"),
    ).exclude(student__gender__code=gender)
    other_holds = open_booking_holds().filter(
        bed__room_id=OuterRef("pk"),
    ).exclude(participant__student__gender__code=gender)

    return (
        Room.objects.filter(
            floor__status=Floor.FloorStatus.ACTIVE,
            floor__is_restricted=False,
            floor__building__is_active=True,
            floor__building__campus__is_active=True,
            floor__building__campus__university__is_active=True,
            floor__building__campus_id__in=campuses,
            floor__building__student_population=populations.pop(),
            floor__building__gender_policy__in=(building_gender, Building.GenderPolicy.MIXED),
            floor__building__name__icontains=building_search,
            floor__building_id__in=open_periods(now).order_by().values("building_id"),
        )
        .exclude(
            floor__building__gender_policy=Building.GenderPolicy.MIXED,
            floor__gender_configuration=incompatible_floor,
        )
        .filter(~Exists(other_assignments), ~Exists(other_holds))
        .with_capacity_metrics()
        .annotate(
            uncommitted_beds=Count(
                "beds", filter=Q(beds__in=_available_beds()), distinct=True,
            ),
        )
        .filter(uncommitted_beds__gte=len(students))
        .select_related("floor__building__campus")
        .order_by("floor__building__campus_id", "floor__building_id", "floor_id", "position")
    )


BOOKING_QUEUE_STATUSES = {
    "review": BookingRequest.Status.PENDING_ADMIN_REVIEW,
    "allocation": BookingRequest.Status.APPROVED,
    "consent": BookingRequest.Status.AWAITING_STUDENT_CONFIRMATION,
}


def student_bookings(actor, *, include_invitations):
    """Read applications and, optionally, invitations from booking snapshots."""
    participant = BookingParticipant.objects.filter(
        booking_id=OuterRef("pk"), student__user_id=actor.pk,
    )
    visible = Q(applicant__user_id=actor.pk)
    if include_invitations:
        visible |= Q(Exists(participant))
    return BookingRequest.objects.filter(visible).select_related(
        "room__floor__building__campus", "period", "applicant",
    ).annotate(my_consent=Subquery(participant.values("consent_status")))
