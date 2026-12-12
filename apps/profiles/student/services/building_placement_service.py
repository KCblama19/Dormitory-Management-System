from django.db import transaction
from django.db.models import Q

from apps.accommodations.models import Building
from apps.core.exceptions import ConflictError, PermissionDenied, ValidationError
from apps.core.policies import AcademicPolicy
from apps.profiles.models import Student, StudentAssignCampus, StudentBuildingPlacement


class BuildingPlacementService:
    @staticmethod
    @transaction.atomic
    def authorize(*, actor, student, building, start_date, reason):
        """Authorize a building from the effective date without committing a bed."""
        if not AcademicPolicy.is_global_admin(actor):
            raise PermissionDenied("Only global administrators can authorize building placement.")
        student = Student.objects.select_for_update(of=("self",)).select_related("gender").get(pk=student.pk)
        placements = list(
            StudentAssignCampus.objects.filter(student=student, start_date__lte=start_date)
            .filter(Q(end_date__isnull=True) | Q(end_date__gt=start_date))
            .order_by("pk")[:2]
        )
        if len(placements) != 1:
            raise ConflictError("Resolve the student's campus placement for this date first.")
        campus_placement = placements[0]
        other_campuses = StudentAssignCampus.objects.filter(student=student).exclude(pk=campus_placement.pk).filter(
            Q(end_date__isnull=True) | Q(end_date__gt=start_date)
        )
        if campus_placement.end_date:
            other_campuses = other_campuses.filter(start_date__lt=campus_placement.end_date)
        if other_campuses.exists():
            raise ConflictError("Resolve overlapping campus placements before authorizing a building.")
        building = Building.objects.select_related("campus__university").select_for_update().filter(
            pk=building.pk, campus_id=campus_placement.campus_id, is_active=True,
            campus__is_active=True, campus__university__is_active=True,
        ).first()
        if building is None:
            raise ValidationError("Select an operational building within the student's effective campus.")
        nationality = student.nationality.code
        population = Building.StudentPopulation.CHINESE if nationality == "CN" else Building.StudentPopulation.INTERNATIONAL
        if not nationality or building.student_population != population:
            raise ValidationError("The student does not match the building's population policy.")
        gender = student.gender.code if student.gender_id else None
        required_gender = {
            Building.GenderPolicy.MALE_ONLY: "M",
            Building.GenderPolicy.FEMALE_ONLY: "F",
        }.get(building.gender_policy)
        if gender not in {"M", "F"} or (required_gender and gender != required_gender):
            raise ValidationError("The student does not match the building's gender policy.")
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
        return placement
