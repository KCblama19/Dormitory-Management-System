from dataclasses import dataclass

from django import forms
from django.db import transaction
from django.db.models import Exists, OuterRef, Prefetch, Q

from apps.assignments.models import Assignment
from apps.assignments.services.commitment_queries import student_allocation_commitments
from apps.core.exceptions import ConflictError, PermissionDenied
from apps.core.forms import StyledFormMixin
from apps.core.policies import AcademicPolicy
from apps.core.policies.actor import current_actor
from apps.profiles.models import Student, StudentAssignCampus, StudentBuildingPlacement
from apps.profiles.student.services.building_placement_service import (
    BuildingPlacementService, assess_building_compatibility,
)
from apps.profiles.student.services.campus_assignment_service import CampusAssignmentService


class AllocationAuthorizationForm(StyledFormMixin, forms.Form):
    reason = forms.CharField(label="Authorization reason", max_length=255, widget=forms.Textarea(attrs={"rows": 2}))


@dataclass(frozen=True)
class EligibilityIssue:
    student: Student
    explanation: str
    operation: str = ""
    campus_version: str = ""


def authorization_students(building, day, *, global_admin):
    """Read diagnostics within the roster's building scope for scoped operators."""
    assignments, allocations, bookings = student_allocation_commitments(student_id=OuterRef("pk"))
    placements = StudentAssignCampus.objects.filter(history_decision__isnull=True).prefetch_related("building_placements")
    students = Student.objects.select_related("user", "gender").prefetch_related(
        Prefetch("campus_assignments", queryset=placements, to_attr="authorization_campuses"),
    ).annotate(
        occupied=Exists(assignments.filter(status=Assignment.Status.CHECKED_IN)),
        reserved=Exists(assignments.filter(status=Assignment.Status.RESERVED)),
        pending_allocation=Exists(allocations),
        pending_booking=Exists(bookings),
    )
    if not global_admin:
        designated = StudentBuildingPlacement.objects.effective_on(day).filter(
            campus_placement__student_id=OuterRef("pk"), building=building,
        )
        students = students.filter(
            Q(Exists(designated)) | Q(Exists(assignments.filter(bed__room__floor__building=building))),
        )
    return students.order_by("student_id", "pk")


def eligibility_issue(student, building, day):
    def issue(explanation, operation="", campus=None):
        version = f"{campus.pk}:{campus.updated_at.isoformat()}" if campus else ""
        return EligibilityIssue(student, explanation, operation, version)

    if student.occupied:
        return issue("The student is checked in. Use the transfer or checkout workflow from the occupied assignment.")
    if student.reserved:
        return issue("The student has an active reservation. Review it in Assignments before allocating another bed.")
    if student.pending_allocation:
        return issue("The student has an unfinished allocation. Open the existing request in Allocations.")
    if student.pending_booking:
        return issue("The student has accepted an open booking. Resolve that booking before allocating a bed.")
    if not student.user.is_active or student.user.accountStatus != "ACTIVE" or student.user.account_type != "STUDENT":
        return issue("The student needs an active student account.")
    if student.admission_status != Student.AdmissionStatus.ACCEPTED:
        return issue("The student’s admission must be accepted before allocation.")
    if student.eligibility_status != Student.EligibilityStatus.ELIGIBLE:
        return issue("The student’s housing eligibility must be granted before allocation.")
    compatibility = assess_building_compatibility(
        building=building, campus=building.campus, nationality=student.nationality, gender=student.gender,
    )
    if compatibility:
        return issue(" ".join(compatibility))

    campuses = student.authorization_campuses
    effective_campuses = [
        campus for campus in campuses if campus.start_date <= day and (not campus.end_date or day < campus.end_date)
    ]
    if len(effective_campuses) > 1:
        return issue("Campus records conflict on the expected arrival. Review the institutional placement history.")
    if not effective_campuses:
        if any(campus.start_date > day for campus in campuses):
            return issue("Campus placement is scheduled after the expected arrival. Review the planned dates.")
        explanation = (
            "Prior campus placement has ended. A new campus placement and building designation are needed."
            if campuses else "No campus placement covers the expected arrival."
        )
        return issue(explanation, "campus_and_building")

    campus = effective_campuses[0]
    if campus.campus_id != building.campus_id:
        return issue("An effective placement exists at another campus. Review the institutional campus placement.")
    designations = list(campus.building_placements.all())
    effective = [
        placement for placement in designations
        if placement.start_date <= day and (not placement.end_date or day < placement.end_date)
    ]
    if len(effective) > 1:
        return issue("Building designations conflict on the expected arrival. Review the institutional placement history.")
    if effective:
        if effective[0].building_id != building.pk:
            return issue("The student is designated to another building at the expected arrival. Review building placement.")
        return None
    if any(placement.start_date > day for placement in designations):
        return issue("Building designation starts after the expected arrival. Review the scheduled authorization.")
    explanation = (
        "The prior building designation has expired. A new designation is needed."
        if designations else "No building designation covers the expected arrival."
    )
    return issue(explanation, "building", campus)


@transaction.atomic
def establish_allocation_authorization(*, actor, student_id, building, day, reason, reviewed):
    """Recheck the proposed addition under the same student lock used by allocation."""
    actor = current_actor(actor, lock=True)
    if not AcademicPolicy.can_create_campus_assignment(actor):
        raise PermissionDenied("Only global administrators can establish institutional authorization.")
    if Student.objects.select_for_update().filter(pk=student_id).first() is None:
        raise ConflictError("The student record is no longer available.")
    student = authorization_students(building, day, global_admin=True).get(pk=student_id)
    issue = eligibility_issue(student, building, day)
    if not issue or not issue.operation or reviewed != [issue.operation, issue.campus_version]:
        raise ConflictError("The student’s authorization or housing status changed. Review eligibility again.")
    if issue.operation == "campus_and_building":
        CampusAssignmentService.assign_student(
            actor=actor, student=student, campus=building.campus, building=building, start_date=day, reason=reason,
        )
    else:
        BuildingPlacementService.authorize(
            actor=actor, student=student, building=building, start_date=day, reason=reason,
        )
