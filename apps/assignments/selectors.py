from django.db.models import F, Q
from django.db.models.functions import Coalesce

from apps.accommodations.models import Bed, Building, Floor
from apps.assignments.models import TransferRequest
from apps.assignments.services.commitment_queries import (
    active_housing_assignments,
    exclude_committed_beds,
    open_booking_holds,
)
from apps.core.policies.transfer_policy import TransferPolicy


def transfer_destination_beds(actor, source):
    """Return advisory inventory choices; the transfer service rechecks under locks."""
    student = source.student
    if not student.nationality.code:
        return Bed.objects.none()
    campus_ids = student.campus_assignments.filter(
        academic_year__is_current=True, status="ACTIVE",
    ).values("campus_id")
    population = (
        Building.StudentPopulation.CHINESE
        if student.nationality.code == "CN"
        else Building.StudentPopulation.INTERNATIONAL
    )
    beds = Bed.objects.available().with_hierarchy().filter(
        room__floor__status=Floor.FloorStatus.ACTIVE,
        room__floor__is_restricted=False,
        room__floor__building__is_active=True,
        room__floor__building__campus__is_active=True,
        room__floor__building__campus__university__is_active=True,
        room__floor__building__student_population=population,
        room__floor__building__campus_id__in=campus_ids,
    ).alias(
        configured_capacity=Coalesce(
            "room__bed_configuration_override__bed_count",
            "room__floor__bed_configuration_override__bed_count",
            "room__floor__building__default_bed_configuration__bed_count",
        ),
    ).filter(position__lte=F("configured_capacity"))

    mixed = Q(room__floor__building__gender_policy=Building.GenderPolicy.MIXED)
    compatible = mixed & (
        Q(room__floor__gender_configuration=Floor.GenderConfiguration.MIXED)
        | Q(room__floor__gender_configuration__isnull=True)
        | Q(room__floor__gender_configuration="")
    )
    gender = student.gender.code
    if gender in ("M", "F"):
        building_gender, floor_gender = (
            (Building.GenderPolicy.MALE_ONLY, Floor.GenderConfiguration.MALE)
            if gender == "M"
            else (Building.GenderPolicy.FEMALE_ONLY, Floor.GenderConfiguration.FEMALE)
        )
        compatible |= Q(room__floor__building__gender_policy=building_gender) | (
            mixed & Q(room__floor__gender_configuration=floor_gender)
        )

    beds = exclude_committed_beds(beds.filter(compatible)).exclude(
        pk__in=TransferRequest.objects.filter(
            status__in=TransferRequest.OPEN_STATUSES,
        ).values("destination_bed_id"),
    ).exclude(
        room_id__in=active_housing_assignments().exclude(student__gender__code=gender)
        .values("bed__room_id"),
    ).exclude(
        room_id__in=open_booking_holds().exclude(participant__student__gender__code=gender)
        .values("bed__room_id"),
    )
    if not TransferPolicy.is_global_admin(actor):
        beds = beds.for_building(source.bed.room.floor.building_id)
    return beds.order_by(
        "room__floor__building__campus__name", "room__floor__building__name",
        "room__floor__floor_number", "room__position", "position",
    )
