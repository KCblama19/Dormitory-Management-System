from django.db import transaction

from apps.core.audit.services import record
from apps.notifications.services import publish
from django.db.models import Q

from apps.accommodations.models import Building
from apps.core.db.locking import get_locked_instance
from apps.core.exceptions import ConflictError, PermissionDenied, ValidationError
from apps.core.policies.actor import current_actor
from apps.core.policies import AcademicPolicy
from apps.profiles.models import Student, StudentAssignCampus, StudentBuildingPlacement


def assess_building_compatibility(*, building, campus, nationality, gender) -> list[str]:
    """Validate explicit building authorization without writing or locking records."""
    if building is None:
        return []
    if (
        campus is None or building.campus_id != campus.pk
        or not building.is_active or not campus.is_active or not campus.university.is_active
    ):
        return ["Select an operational building within the assigned campus."]

    errors = []
    nationality_code = getattr(nationality, "code", nationality)
    population = (
        Building.StudentPopulation.CHINESE
        if nationality_code == "CN" else Building.StudentPopulation.INTERNATIONAL
    )
    if not nationality_code or building.student_population != population:
        errors.append("The student does not match the building's population policy.")

    gender_code = getattr(gender, "code", None)
    required_gender = {
        Building.GenderPolicy.MALE_ONLY: "M",
        Building.GenderPolicy.FEMALE_ONLY: "F",
    }.get(building.gender_policy)
    if gender_code not in {"M", "F"} or (required_gender and gender_code != required_gender):
        errors.append("The student does not match the building's gender policy.")
    return errors


class BuildingPlacementService:
    @staticmethod
    @transaction.atomic
    def end(*, actor, student, placement_id, end_date, reason):
        actor = current_actor(actor, lock=True)
        if not AcademicPolicy.is_global_admin(actor):
            raise PermissionDenied("Only global administrators can end building placement.")
        Student.objects.select_for_update().get(pk=student.pk)
        placement = StudentBuildingPlacement.objects.select_for_update(of=("self",)).filter(
            pk=placement_id, campus_placement__student=student,
        ).first()
        if placement is None or placement.ended_by_id or (
            placement.end_date and placement.end_date < end_date
        ):
            raise ConflictError("Reload the building placement before changing it.")
        if end_date <= placement.start_date or not reason.strip() or len(reason.strip()) > 255:
            raise ValidationError("Enter a reason and an end date after the placement start.")
        from apps.assignments.services.commitment_queries import placement_commitments

        if any(records.exists() for records in placement_commitments(student).values()):
            raise ConflictError(
                "Resolve the open housing records below before ending building placement, "
                "or use a coordinated transfer from the occupied assignment."
            )
        placement = BuildingPlacementService._close(placement, actor, end_date, reason)
        record("placement.building_ended", placement, actor=actor, building=placement.building)
        return placement

    @staticmethod
    def _close(placement, actor, day, reason):
        """Persist the close of a locked, validated authorization."""
        placement.end_date, placement.ended_by, placement.end_reason = day, actor, reason.strip()
        placement.save(update_fields=["end_date", "ended_by", "end_reason", "updated_at"])
        return placement

    @staticmethod
    @transaction.atomic
    def change(*, actor, student, placement_id, building, start_date, reason):
        previous = BuildingPlacementService.end(
            actor=actor, student=student, placement_id=placement_id, end_date=start_date, reason=reason,
        )
        if previous.building_id == building.pk:
            raise ValidationError("Choose a different building for the change.")
        return BuildingPlacementService.authorize(
            actor=actor, student=student, building=building, start_date=start_date, reason=reason,
        )

    @staticmethod
    @transaction.atomic
    def authorize(*, actor, student, building, start_date, reason):
        """Authorize a building from the effective date without committing a bed."""
        actor = current_actor(actor, lock=True)
        if not AcademicPolicy.is_global_admin(actor):
            raise PermissionDenied("Only global administrators can authorize building placement.")
        student = Student.objects.select_for_update(of=("self",)).select_related("gender").get(pk=student.pk)
        placements = list(
            StudentAssignCampus.objects.covering_date(start_date).filter(student=student)
            .order_by("pk")[:2]
        )
        if len(placements) != 1:
            raise ConflictError("Resolve the student's campus placement for this date first.")
        campus_placement = placements[0]
        other_campuses = StudentAssignCampus.objects.filter(student=student, history_decision__isnull=True).exclude(pk=campus_placement.pk).filter(
            Q(end_date__isnull=True) | Q(end_date__gt=start_date)
        )
        if campus_placement.end_date:
            other_campuses = other_campuses.filter(start_date__lt=campus_placement.end_date)
        if other_campuses.exists():
            raise ConflictError("Resolve overlapping campus placements before authorizing a building.")
        from apps.university.models import University
        from apps.accommodations.models import Campus
        university = get_locked_instance(University, campus_placement.campus.university_id, mode="shared")
        campus = get_locked_instance(Campus, campus_placement.campus_id, mode="shared")
        try:
            building = get_locked_instance(Building, building.pk, mode="shared")
        except Building.DoesNotExist as exc:
            raise ValidationError("The selected building is unavailable.") from exc
        if campus.university_id != university.pk:
            raise ValidationError("The campus configuration changed. Reload the placement.")
        errors = assess_building_compatibility(
            building=building, campus=campus, nationality=student.nationality, gender=student.gender,
        )
        if errors:
            raise ValidationError(errors[0])
        overlaps = StudentBuildingPlacement.objects.filter(campus_placement__student=student).filter(
            Q(end_date__isnull=True) | Q(end_date__gt=start_date)
        )
        if campus_placement.end_date:
            overlaps = overlaps.filter(start_date__lt=campus_placement.end_date)
        if overlaps.exists():
            raise ConflictError("Resolve the existing building placement before authorizing another.")
        placement = StudentBuildingPlacement(
            campus_placement=campus_placement, building=building, start_date=start_date,
            end_date=campus_placement.end_date, reason=reason.strip(), authorized_by=actor,
        )
        if not placement.reason or len(placement.reason) > 255:
            raise ValidationError("Enter a building placement reason of up to 255 characters.")
        placement.save()
        publish("housing_authorized", recipients=[student.user_id], occurrence=placement.pk)
        record("placement.building_authorized", placement, actor=actor, building=building)
        return placement
