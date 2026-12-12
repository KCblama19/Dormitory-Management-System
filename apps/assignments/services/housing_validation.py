from apps.accommodations.models import Bed, Building, Floor
from apps.assignments.selectors import operational_bed_positions
from apps.assignments.services.commitment_queries import active_housing_assignments, open_booking_holds
from apps.core.exceptions import ConflictError
from apps.core.policies.base import BasePolicy
from apps.profiles.models import StudentBuildingPlacement
from apps.profiles.student.services.building_placement_service import assess_building_compatibility


def validate_housing_student(student, assignment):
    """Check the student's account and housing review before a physical arrival."""
    if (
        not BasePolicy.is_student_account(student.user)
        or student.admission_status != student.AdmissionStatus.ACCEPTED
        or student.eligibility_status != student.EligibilityStatus.ELIGIBLE
        or assignment.review_status in {assignment.ReviewStatus.PENDING, assignment.ReviewStatus.REJECTED}
    ):
        raise ConflictError(
            "The student must be eligible and clear of pending or rejected eligibility reviews before arrival."
        )


def require_building_authorization(student, building, day):
    if not StudentBuildingPlacement.objects.effective_on(day).filter(
        campus_placement__student=student, building=building,
    ).exists():
        raise ConflictError(
            "The student does not have effective placement in this building on the arrival date. "
            "Review institutional placement or resolve the reservation before arrival."
        )


def validate_housing_bed(student, bed, *, reservation=None):
    """Validate the exact bed and sharing rules under the caller's housing locks."""
    room = bed.room
    floor = room.floor
    building = floor.building
    if not operational_bed_positions(Bed.objects.filter(pk=bed.pk)).exists():
        raise ConflictError("The assigned bed is unavailable or outside configured capacity.")
    errors = assess_building_compatibility(
        building=building, campus=building.campus, nationality=student.nationality, gender=student.gender,
    )
    if errors:
        raise ConflictError(errors[0])
    gender = student.gender.code
    if building.gender_policy == Building.GenderPolicy.MIXED:
        floor_gender = {
            Floor.GenderConfiguration.MALE: "M",
            Floor.GenderConfiguration.FEMALE: "F",
        }.get(floor.gender_configuration)
        if floor_gender not in (None, gender):
            raise ConflictError("The student does not match the floor's gender policy.")

    assignments = active_housing_assignments()
    if reservation is not None:
        assignments = assignments.exclude(pk=reservation.pk)
    holds = open_booking_holds().filter(bed__room=room)
    if assignments.filter(bed=bed).exists():
        raise ConflictError("The bed already has an active assignment. Review the exact reservation.")
    if holds.filter(bed=bed).exists():
        raise ConflictError("The bed is held for a booking request. Review the exact reservation.")
    if (
        assignments.filter(bed__room=room).exclude(student__gender__code=gender).exists()
        or holds.exclude(participant__student__gender__code=gender).exists()
    ):
        raise ConflictError("The room has incompatible housing commitments.")
