from django.db.models import Q

from apps.assignments.services.commitment_queries import placement_commitments
from apps.core.exceptions import ConflictError, ValidationError
from apps.profiles.models import StudentAssignCampus, StudentBuildingPlacement
from apps.profiles.student.services.academic_year_service import AcademicYearService
from apps.profiles.student.services.building_placement_service import BuildingPlacementService
from apps.profiles.student.services.campus_assignment_service import CampusAssignmentService


def _review_placement(source, destination, day):
    """Find the authoritative interval to preserve or change under the student lock."""
    source_building = source.bed.room.floor.building
    target = destination.room.floor.building
    student_id = source.student_id
    placements = StudentBuildingPlacement.objects.filter(campus_placement__student_id=student_id)
    placement = placements.effective_on(day).select_for_update(of=("self",)).first()
    if placement is None:
        raise ConflictError("Resolve missing or conflicting institutional placement before coordinating this transfer.")
    campus = StudentAssignCampus.objects.select_for_update(of=("self",)).get(pk=placement.campus_placement_id)

    change = placement.building_id != target.pk
    if change:
        if placement.building_id != source_building.pk:
            raise ConflictError("The student's institutional placement differs from the occupied building. Review placement before coordinating a move.")
        cross_campus = campus.campus_id != target.campus_id
        if day <= placement.start_date or (cross_campus and day <= campus.start_date):
            raise ConflictError("A placement interval cannot end on its start date. Choose a later move date or review placement.")
        continuing = Q(end_date__isnull=True) | Q(end_date__gt=day)
        if (
            placement.end_date is not None or placement.ended_by_id or campus.end_date is not None
            or placements.exclude(pk=placement.pk).filter(continuing).exists()
            or StudentAssignCampus.objects.filter(student_id=student_id, history_decision__isnull=True)
            .exclude(pk=campus.pk).filter(continuing).exists()
        ):
            raise ConflictError("A scheduled institutional placement conflicts with this move. Review those intervals before coordinating a transfer.")
    return campus, placement, change


def _evidence(source, destination, day, reviewed, year_id):
    campus, placement, change = reviewed
    source_building = source.bed.room.floor.building
    target = destination.room.floor.building
    return {
        "campus_placement": campus.pk,
        "campus_version": campus.updated_at.isoformat(),
        "building_placement": placement.pk,
        "building_version": placement.updated_at.isoformat(),
        "source_building": source_building.pk,
        "source_timezone": source_building.campus.timezone,
        "destination_bed": str(destination.pk),
        "destination_building": target.pk,
        "destination_campus": target.campus_id,
        "destination_timezone": target.campus.timezone,
        "reviewed_date": day.isoformat(),
        "academic_year": year_id,
        "change": change,
    }


def _require_clear_commitments(student, *, transfer=None, reservation=None):
    commitments = placement_commitments(student)
    if transfer is not None:
        commitments["transfers"] = commitments["transfers"].exclude(pk=transfer.pk)
    if reservation is not None:
        # The transfer service has verified this exact reservation's owner, bed and state.
        commitments["reservations"] = commitments["reservations"].exclude(pk=reservation.pk)
    if any(records.exists() for records in commitments.values()):
        raise ConflictError("Resolve other open housing commitments on the student's building placements page before proceeding.")


def prepare_transfer_placement(source, destination, day, *, source_today, confirmed, year, reason):
    reviewed = _review_placement(source, destination, day)
    campus, placement, change = reviewed
    if change:
        if not confirmed:
            raise ValidationError("Confirm institutional authorization to change placement when the student moves.")
        if not StudentBuildingPlacement.objects.effective_on(source_today).filter(pk=placement.pk).exists():
            raise ConflictError("The occupied building must match the student's current authorized placement before creating this plan.")
        if len(reason) > 255:
            raise ValidationError("Use up to 255 characters for the institutional transfer reason.")
        if campus.campus_id != destination.room.floor.building.campus_id:
            if year is None:
                raise ValidationError("Choose the academic year for the destination campus placement.")
            year = AcademicYearService.lock_for_reference(year, require_active=True)
        else:
            year = None
        _require_clear_commitments(source.student)
    else:
        year = None
    return _evidence(source, destination, day, reviewed, year.pk if year else None), year


def revalidate_transfer_placement(transfer, source, destination, day, *, reservation=None):
    """Reconcile only this exact plan and reservation with the locked placement state."""
    plan = transfer.placement_plan
    requested = transfer.requested_move_date
    if reservation is None and plan["change"] and day != requested:
        raise ConflictError("Approve the reviewed placement date or cancel and prepare a new coordinated transfer.")
    reviewed = _review_placement(source, destination, day)
    if _evidence(source, destination, requested, reviewed, transfer.placement_academic_year_id) != plan:
        raise ConflictError("The reviewed placement or destination changed. Cancel this transfer and review the current records.")
    campus, _, change = reviewed
    if change:
        if campus.campus_id != destination.room.floor.building.campus_id:
            AcademicYearService.lock_for_reference(transfer.placement_academic_year, require_active=True)
        _require_clear_commitments(source.student, transfer=transfer, reservation=reservation)
    return reviewed


def apply_transfer_placement(transfer, destination, reviewed, actor, day):
    """Apply a validated interval transition while the physical move is locked."""
    campus, placement, change = reviewed
    if not change:
        return
    target = destination.room.floor.building
    reason = transfer.transfer_reason
    BuildingPlacementService._close(placement, actor, day, reason)
    if campus.campus_id != target.campus_id:
        campus.status = StudentAssignCampus.AssignmentStatus.TRANSFERRED
        campus.end_date = day
        CampusAssignmentService._save(campus, ("status", "end_date"))
        campus = CampusAssignmentService._save(StudentAssignCampus(
            student_id=campus.student_id, campus_id=target.campus_id,
            academic_year=transfer.placement_academic_year, start_date=day, reason=reason,
        ))

    StudentBuildingPlacement.objects.create(
        campus_placement=campus, building=target, start_date=day,
        reason=reason, authorized_by=actor,
    )
