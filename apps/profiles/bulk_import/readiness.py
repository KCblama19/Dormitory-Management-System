
"""Assess proposed student creation data for accommodation readiness."""

from dataclasses import dataclass, field
from datetime import date, datetime
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from django.utils import timezone

from apps.profiles.student.models.student_models import Student
from apps.profiles.student.services.building_placement_service import assess_building_compatibility


@dataclass(frozen=True)
class AccommodationReadiness:
    """
    Describe the result of assessing proposed student creation data.

    ready=True:
        Basic accommodation prerequisites are satisfied.

    ready=False:
        One or more accommodation prerequisites are missing.

    ready=None:
        No known prerequisite is missing, but a target check-in
        date has not been supplied.
    """

    ready: bool | None

    blockers: dict[str, list[str]] = field(
        default_factory=dict,
    )

def assess_student_creation(
    cleaned_data: dict,
    *,
    expected_check_in: date | None,
) -> AccommodationReadiness:
    """
    Assess a validated proposed student record.

    A newly provisioned account is expected to be active and
    claimable. Existing account state and identity reconciliation
    must be assessed by the import planning service separately.

    This assessment includes basic institutional placement and
    building compatibility requirements. It does not evaluate
    room availability, bed commitments or open booking periods.
    """
    blockers = {}

    def add_error(field_name: str, message: str):
        blockers.setdefault(
            field_name,
            [],
        ).append(message)

    if (
        cleaned_data.get("admission_status")
        != Student.AdmissionStatus.ACCEPTED
    ):
        add_error(
            "admission_status",
            "Admission must be accepted before accommodation.",
        )

    if (
        cleaned_data.get("eligibility_status")
        != Student.EligibilityStatus.ELIGIBLE
    ):
        add_error(
            "eligibility_status",
            "The student must be approved for accommodation.",
        )

    gender = cleaned_data.get("gender_id")

    if (
        gender is None
        or not gender.is_active
        or gender.code not in {"M", "F"}
    ):
        add_error(
            "gender_id",
            "A supported active housing gender is required.",
        )

    if not cleaned_data.get("nationality"):
        add_error(
            "nationality",
            "Nationality is required for housing population rules.",
        )

    campus = cleaned_data.get("campus_id")
    placement_start = cleaned_data.get("campus_start_date")

    if campus is None:
        add_error(
            "campus_id",
            "An academic campus placement is required.",
        )

    elif (
        not campus.is_active
        or not campus.university.is_active
    ):
        add_error(
            "campus_id",
            "The campus and its university must be operational.",
        )

    building = cleaned_data.get("building_id")

    if building is None:
        add_error(
            "building_id",
            "An explicit building placement is required.",
        )

    else:
        compatibility_errors = assess_building_compatibility(
            building=building,
            campus=campus,
            nationality=cleaned_data.get("nationality"),
            gender=gender,
        )

        for message in compatibility_errors:
            add_error("building_id", message)

    if placement_start is None:
        add_error(
            "campus_start_date",
            "A campus placement start date is required.",
        )

    if expected_check_in is None:
        return AccommodationReadiness(
            ready=False if blockers else None,
            blockers=blockers,
        )

    if (
        not isinstance(expected_check_in, date)
        or isinstance(expected_check_in, datetime)
    ):
        add_error(
            "expected_check_in",
            "Expected check-in must be a calendar date.",
        )

        return AccommodationReadiness(
            ready=False,
            blockers=blockers,
        )

    if campus is not None:
        try:
            campus_timezone = ZoneInfo(campus.timezone)

            local_today = timezone.localdate(
                timezone=campus_timezone,
            )

        except (ZoneInfoNotFoundError, ValueError):
            add_error(
                "campus_id",
                "The campus timezone configuration is invalid.",
            )

        else:
            if expected_check_in < local_today:
                add_error(
                    "expected_check_in",
                    "Expected check-in cannot be in the "
                    "past in the selected campus timezone.",
                )

    if (
        placement_start is not None
        and placement_start > expected_check_in
    ):
        add_error(
            "campus_start_date",
            "Campus placement must begin on or before "
            "the expected check-in date.",
        )

    return AccommodationReadiness(
        ready=not blockers,
        blockers=blockers,
    )
