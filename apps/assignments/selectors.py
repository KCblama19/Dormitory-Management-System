from django.core.exceptions import PermissionDenied
from django.db.models import DateField, Exists, ExpressionWrapper, F, Func, OuterRef, Q
from django.db.models.functions import Cast, Coalesce, Now

from apps.accommodations.models import Bed, Building, Floor
from apps.assignments.models import Assignment, AssignmentExtension, CheckoutRequest, TransferBatch, TransferConsent, TransferRequest
from apps.assignments.services.commitment_queries import (
    active_housing_assignments,
    exclude_committed_beds,
    open_booking_holds,
)
from apps.core.policies.assignment_policy import AssignmentPolicy
from apps.core.policies.transfer_policy import TransferPolicy


def operational_bed_conditions():
    return Q(
        status=Bed.Status.AVAILABLE,
        room__floor__status=Floor.FloorStatus.ACTIVE,
        room__floor__is_restricted=False,
        room__floor__building__is_active=True,
        room__floor__building__campus__is_active=True,
        room__floor__building__campus__university__is_active=True,
        position__lte=F("configured_capacity"),
    )


def with_configured_bed_capacity(beds):
    return beds.alias(
        configured_capacity=Coalesce(
            "room__bed_configuration_override__bed_count",
            "room__floor__bed_configuration_override__bed_count",
            "room__floor__building__default_bed_configuration__bed_count",
        ),
    )


def operational_bed_positions(beds):
    """Filter physically available beds to usable hierarchy and configured positions."""
    return with_configured_bed_capacity(beds).filter(operational_bed_conditions())


def transfer_destination_beds(actor, source, day=None):
    """Return advisory inventory choices; the transfer service rechecks under locks."""
    student = source.student
    if not student.nationality.code or student.gender.code not in ('M', 'F'):
        return Bed.objects.none()
    from apps.profiles.student.models.building_placement import StudentBuildingPlacement
    population = (
        Building.StudentPopulation.CHINESE
        if student.nationality.code == "CN"
        else Building.StudentPopulation.INTERNATIONAL
    )
    beds = operational_bed_positions(Bed.objects.with_hierarchy()).filter(
        room__floor__building__student_population=population,
    )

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
    source_building_id = source.bed.room.floor.building_id
    admin = TransferPolicy.is_global_admin(actor)
    if not StudentBuildingPlacement.objects.effective_on(day).filter(
        campus_placement__student=student, building_id=source_building_id,
    ).exists():
        beds = beds.exclude(room__floor__building_id=source_building_id) if admin else Bed.objects.none()
    elif not admin:
        beds = beds.for_building(source_building_id)
    return beds.order_by(
        "room__floor__building__campus__name", "room__floor__building__name",
        "room__floor__floor_number", "room__position", "position",
    )


def assignments_with_hierarchy():
    return Assignment.objects.select_related(
        "student",
        "bed__room__floor__building__campus__university",
        "allocation_member__allocation_request",
    )


def assignments_visible_to(actor):
    """Return the Assignments this actor may find through the web views."""
    assignments = assignments_with_hierarchy()

    if AssignmentPolicy.is_global_admin(actor):
        return assignments

    if AssignmentPolicy.is_student_account(actor):
        return assignments.filter(student__user_id=actor.pk)

    building = AssignmentPolicy.managed_building(actor)
    if building is not None and AssignmentPolicy.works_in_building(actor, building):
        return assignments.filter(bed__room__floor__building_id=building.pk)

    raise PermissionDenied("You do not have permission to view assignments.")


def assignment_work_options(actor):
    if AssignmentPolicy.is_student_account(actor):
        return {}
    options = {
        "arrivals": "Arrivals",
        "overdue": "Overdue reservations",
        "transfers": "Open transfers",
    }
    if AssignmentPolicy.is_global_admin(actor) or AssignmentPolicy.manages_building(
        actor, AssignmentPolicy.managed_building(actor),
    ):
        options.update({
            "extensions": "Deadline extensions",
            "checkout": "Checkout requests",
            "eligibility": "Eligibility reviews",
        })
    return options

def visible_source_transfers(transfers, actor):
    """Restrict destination disclosure on a visible source assignment."""
    if AssignmentPolicy.is_global_admin(actor) or AssignmentPolicy.is_student_account(actor):
        return transfers
    return transfers.filter(
        destination_bed__room__floor__building_id=F("source_assignment__bed__room__floor__building_id"),
    )


def assignment_deadlines(assignments):
    campus_date = Cast(
        Func(F("bed__room__floor__building__campus__timezone"), Now(), function="timezone"),
        DateField(),
    )
    return assignments.alias(
        campus_date=campus_date,
        last_day=ExpressionWrapper(F("check_in_deadline") + F("grace_period_days"), DateField()),
    )


def filter_assignment_work(assignments, item, actor):
    assignments = assignment_deadlines(assignments)
    reserved = Q(status=Assignment.Status.RESERVED)
    ordinary = reserved & Q(transfer_request__isnull=True)
    checked_in = Q(status=Assignment.Status.CHECKED_IN)
    timely = Q(last_day__gte=F("campus_date"))
    if item == "arrivals":
        return assignments.filter(ordinary & timely)
    if item == "overdue":
        return assignments.filter(reserved, check_in_deadline__lt=F("campus_date"))
    if item == "eligibility":
        return assignments.filter(reserved | checked_in, review_status=Assignment.ReviewStatus.PENDING)

    open_transfers = TransferRequest.objects.filter(
        source_assignment_id=OuterRef("pk"), status__in=TransferRequest.OPEN_STATUSES,
    )
    if item == "transfers":
        open_transfers = visible_source_transfers(open_transfers, actor)
        return assignments.filter(checked_in, Exists(open_transfers))
    if item == "extensions":
        pending = AssignmentExtension.objects.filter(
            assignment_id=OuterRef("pk"), status=AssignmentExtension.Status.PENDING,
            requested_check_in_deadline__gt=OuterRef("check_in_deadline"),
        )
        return assignments.filter(ordinary & timely, Exists(pending))
    pending = CheckoutRequest.objects.filter(
        assignment_id=OuterRef("pk"), status=CheckoutRequest.Status.PENDING,
    )
    return assignments.filter(checked_in, Exists(pending), ~Exists(open_transfers))


def student_transfer_batches(actor):
    invitations = TransferConsent.objects.filter(batch_id=OuterRef("pk"), source__student__user=actor)
    return TransferBatch.objects.filter(roommate_group__isnull=False).filter(Exists(invitations)).select_related("roommate_group")


def transfer_batches_visible_to(actor):
    transfers = TransferRequest.objects.filter(batch_id=OuterRef("pk"))
    batches = TransferBatch.objects.filter(
        Q(status__in=[TransferBatch.Status.PENDING, TransferBatch.Status.APPROVED, TransferBatch.Status.REJECTED])
        | Q(Exists(transfers), status=TransferBatch.Status.CONSENT_CLOSED),
    )
    if TransferPolicy.is_global_admin(actor):
        return batches
    if not TransferPolicy.can_start_bulk_transfer(actor):
        return batches.none()
    building = TransferPolicy.managed_building(actor)
    outside = transfers.exclude(
        source_assignment__bed__room__floor__building=building,
        destination_bed__room__floor__building=building,
    )
    return batches.filter(Exists(transfers), ~Exists(outside))
