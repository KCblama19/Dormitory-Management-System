
"""Plan and execute academic record additions for existing students."""

from dataclasses import dataclass, field
from datetime import date, datetime
from datetime import timezone as datetime_timezone

from django.core.exceptions import (
    ValidationError as DjangoValidationError,
)
from django.db import transaction
from django.views.decorators.debug import sensitive_variables

from apps.accounts.models import User
from apps.accommodations.models import Building, Campus
from apps.core.db.locking import get_locked_instance
from apps.core.exceptions import (
    ConflictError,
    NotFoundError,
    ValidationError,
)

from apps.profiles.academic_catalog.program_service import ProgramService

from apps.profiles.bulk_import.defaults import is_blank
from apps.profiles.bulk_import.forms import StudentAcademicImportRowForm
from apps.profiles.bulk_import.references import resolve_row_references
from apps.profiles.bulk_import.tabular import ImportRow
from apps.profiles.bulk_import.updates import (
    STUDENT_ACADEMIC_FIELDS,
    _get_profile,
    _profile_state,
    _require_admin,
    _validate_account,
    _validate_identifier,
)

from apps.profiles.student.models.campus_assignment import (
    StudentAssignCampus,
)
from apps.profiles.student.models.enrollment import StudentEnrollment
from apps.profiles.student.models.building_placement import StudentBuildingPlacement
from apps.profiles.student.services.building_placement_service import BuildingPlacementService

from apps.profiles.student.services.academic_year_service import (
    AcademicYearService,
)
from apps.profiles.student.services.campus_assignment_service import (
    CampusAssignmentService,
)
from apps.profiles.student.services.enrollment_service import (
    EnrollmentService,
)

from apps.university.models import University


ACADEMIC_IMPORT_FIELDS = frozenset({
    "student_id",
    *STUDENT_ACADEMIC_FIELDS,
})


@dataclass(frozen=True)
class AcademicUpdatePlan:
    """
    Represent proposed academic additions for an existing student.

    The plan contains no authentication credentials. Its source
    values and reviewed state are intended for trusted server-side
    processing, not reconstruction from browser-submitted data.
    """

    row_number: int
    identifier: str
    student_pk: int
    academic_year_pk: int

    enrollment_action: str
    campus_action: str

    progression_source_pk: int | None

    enrollment_values: dict = field(repr=False)
    campus_values: dict = field(repr=False)

    source_values: dict = field(repr=False)
    expected_state: dict = field(repr=False)

    @property
    def has_changes(self) -> bool:
        """Determine whether new academic records will be created."""
        return (
            self.enrollment_action in {"CREATE", "PROGRESS"}
            or self.campus_action in {"CREATE", "AUTHORIZE_BUILDING"}
        )

    @property
    def planned_action(self) -> str:
        return "UPDATE" if self.has_changes else "SKIP"


def _serialize_value(value):
    """
    Convert dates and timestamps into stable, JSON-compatible values.

    Normalize aware timestamps to UTC so different representations
    of the same absolute instant compare equally.
    """
    if isinstance(value, datetime):
        if value.tzinfo is not None:
            value = value.astimezone(datetime_timezone.utc)

        return value.isoformat()

    if isinstance(value, date):
        return value.isoformat()

    return value


def _snapshot(instance, fields):
    """Capture reviewed model values without including credentials."""
    if instance is None:
        return None

    return {
        name: _serialize_value(getattr(instance, name))
        for name in fields
    }


def _academic_year_snapshot(year):
    return _snapshot(
        year,
        (
            "pk",
            "name",
            "start_date",
            "end_date",
            "is_active",
        ),
    )


def _enrollment_snapshot(enrollment):
    return _snapshot(
        enrollment,
        (
            "pk",
            "program_id",
            "academic_year_id",
            "is_primary",
            "enrollment_status",
            "start_date",
            "end_date",
            "year_of_study",
            "expected_graduation_date",
            "updated_at",
        ),
    )


def _placement_snapshot(placement):
    return _snapshot(
        placement,
        (
            "pk",
            "campus_id",
            "academic_year_id",
            "status",
            "start_date",
            "end_date",
            "campus_arrival_date",
            "updated_at",
        ),
    )


def _clean_academic_row(row: ImportRow) -> dict:
    """Validate explicit academic inputs without writing records."""
    if row.error:
        raise ValidationError({
            "__all__": [row.error],
        })

    if set(row.values) - ACADEMIC_IMPORT_FIELDS:
        raise ValidationError({
            "__all__": [
                "The row contains fields outside the "
                "academic import schema."
            ],
        })

    values = {
        name: value
        for name, value in row.values.items()
        if not is_blank(value)
    }

    # Spreadsheet cells are not guaranteed to have the types
    # normally supplied by HTML form controls.
    errors = {}

    for name in (
        "enrollment_start_date",
        "expected_graduation_date",
        "campus_start_date",
    ):
        if name in values and not isinstance(
            values[name],
            (str, date),
        ):
            errors[name] = [
                "Enter a valid calendar date."
            ]

    for name in (
        "academic_year",
        "program_code",
    ):
        if name in values and not isinstance(
            values[name],
            str,
        ):
            errors[name] = [
                "Supply a valid institutional text reference."
            ]

    for name in (
        "campus_id",
        "year_of_study",
    ):
        if name in values and (
            isinstance(values[name], bool)
            or not isinstance(values[name], (str, int))
        ):
            errors[name] = [
                "Supply a valid value in the expected format."
            ]

    if errors:
        raise ValidationError(errors)

    resolved = resolve_row_references(
        "students",
        ImportRow(
            number=row.number,
            values=values,
        ),
    )

    if resolved.error:
        raise ValidationError({
            "__all__": [resolved.error],
        })

    form = StudentAcademicImportRowForm(
        resolved.values,
    )

    if not form.is_valid():
        raise ValidationError({
            name: list(messages)
            for name, messages in form.errors.items()
        })

    data = form.cleaned_data

    campus = data.get("campus_id")

    if campus is not None and (
        not campus.is_active
        or not campus.university.is_active
    ):
        raise ValidationError({
            "campus_id": [
                "Select an operational campus."
            ],
        })

    if (
        data["year_of_study"] is not None
        and data["year_of_study"] > 32767
    ):
        raise ValidationError({
            "year_of_study": [
                "Year of study exceeds the supported range."
            ],
        })

    return data


def _validate_candidate(candidate):
    """Reuse existing model validation for a proposed new record."""
    try:
        candidate.full_clean()

    except DjangoValidationError as exc:
        raise ValidationError(
            exc.message_dict,
        ) from exc


def _find_progression_source(student, year, program):
    """
    Select an earlier relevant enrollment when one exists.

    Prefer the latest earlier enrollment in the same program
    that is either active and primary or completed.

    Do not infer progression from a withdrawn, suspended or
    deferred enrollment.
    """
    from django.db.models import Q

    return (
        StudentEnrollment.objects
        .filter(
            student=student,
            program=program,
            academic_year__start_date__lt=year.start_date,
        )
        .filter(
            Q(
                enrollment_status=(
                    StudentEnrollment.EnrollmentStatus.ACTIVE
                ),
                is_primary=True,
            )
            | Q(
                enrollment_status=(
                    StudentEnrollment.EnrollmentStatus.COMPLETED
                ),
            )
        )
        .select_related("academic_year")
        .order_by(
            "-academic_year__start_date",
            "-start_date",
            "-pk",
        )
        .first()
    )


def _plan_enrollment(student, data):
    """
    Determine whether to create, progress or skip an enrollment.

    A matching existing enrollment is never rewritten.
    """
    program = data.get("program_code")

    if program is None:
        return "", {}, None, []

    year = data["academic_year"]

    records = list(
        StudentEnrollment.objects
        .for_student(student)
        .for_academic_year(year)
        .order_by("pk")
    )

    history = [
        _enrollment_snapshot(record)
        for record in records
    ]

    primary = next(
        (
            record
            for record in records
            if (
                record.is_primary
                and record.enrollment_status
                == StudentEnrollment.EnrollmentStatus.ACTIVE
            )
        ),
        None,
    )

    values = {
        "program_id": program.pk,
        "program_code": program.code,
        "start_date": data["enrollment_start_date"].isoformat(),
        "year_of_study": data["year_of_study"],
        "expected_graduation_date": _serialize_value(
            data["expected_graduation_date"],
        ),
    }

    if primary is not None:
        conflicts = {}

        if primary.program_id != program.pk:
            conflicts["program_code"] = [
                "A different primary enrollment already "
                "exists for this academic year."
            ]

        if primary.start_date != data["enrollment_start_date"]:
            conflicts["enrollment_start_date"] = [
                "The existing enrollment has a different "
                "start date. Use the enrollment correction workflow."
            ]

        # Optional blank values mean no requested modification.
        for name in (
            "year_of_study",
            "expected_graduation_date",
        ):
            supplied = data.get(name)

            if (
                supplied is not None
                and supplied != getattr(primary, name)
            ):
                conflicts[name] = [
                    "The existing enrollment contains a "
                    "different value. Use the correction workflow."
                ]

        if conflicts:
            raise ValidationError(conflicts)

        values["record_pk"] = primary.pk

        values["year_of_study"] = primary.year_of_study

        values["expected_graduation_date"] = _serialize_value(
            primary.expected_graduation_date,
        )

        return "SKIP", values, None, history

    # Do not recreate academic records simply because an earlier
    # same-year enrollment was suspended, completed or withdrawn.
    if records:
        raise ValidationError({
            "program_code": [
                "Enrollment history already exists for this "
                "academic year. Review the existing records first."
            ],
        })

    candidate = StudentEnrollment(
        student=student,
        academic_year=year,
        program=program,
        start_date=data["enrollment_start_date"],
        year_of_study=data["year_of_study"],
        expected_graduation_date=(
            data["expected_graduation_date"]
        ),
        is_primary=True,
        enrollment_status=(
            StudentEnrollment.EnrollmentStatus.ACTIVE
        ),
    )

    _validate_candidate(candidate)

    source = _find_progression_source(
        student,
        year,
        program,
    )

    if source is not None:
        prior = source.progressions.filter(effective_date=data["enrollment_start_date"]).first()
        if prior:
            if prior.academic_year_id != year.pk or prior.year_of_study != data["year_of_study"]:
                raise ValidationError({"year_of_study": ["Review the existing progression for this date."]})
            values["record_pk"] = source.pk
            history.append(_enrollment_snapshot(source))
            return "SKIP", values, None, history
        if data["enrollment_start_date"] <= source.start_date:
            raise ValidationError({
                "enrollment_start_date": [
                    "The new enrollment must begin after "
                    "the previous enrollment."
                ],
            })

        return "PROGRESS", values, source, history

    return "CREATE", values, None, history


def _plan_campus(student, data):
    """
    Determine whether to create or skip a campus placement.

    Existing placement corrections and transfers require their
    dedicated administrative workflows.
    """
    campus = data.get("campus_id")

    if campus is None:
        return "", {}, []

    year = data["academic_year"]

    records = list(
        StudentAssignCampus.objects
        .for_student(student)
        .filter(annual_review__isnull=True)
        .order_by("pk")
    )

    history = [
        _placement_snapshot(record)
        for record in records
    ]

    if sum(row.status == StudentAssignCampus.AssignmentStatus.ACTIVE for row in records) > 1:
        raise ValidationError({"campus_id": ["Resolve overlapping campus history before import."]})
    active = next(
        (
            record
            for record in records
            if (
                record.status
                == StudentAssignCampus.AssignmentStatus.ACTIVE
            )
        ),
        None,
    )

    values = {
        "campus_id": campus.pk,
        "campus_code": campus.code,
        "university_code": campus.university.code,
        "start_date": data["campus_start_date"].isoformat(),
        "arrival": _serialize_value(
            data["campus_arrival_date"],
        ),
    }

    if active is not None:
        errors = {}

        if active.campus_id != campus.pk:
            errors["campus_id"] = [
                "A different campus placement already exists. "
                "Use the campus transfer workflow."
            ]

        if active.start_date > data["campus_start_date"] or (active.academic_year_id == year.pk and active.start_date != data["campus_start_date"]):
            errors["campus_start_date"] = [
                "The existing campus placement has a "
                "different start date."
            ]

        arrival = data["campus_arrival_date"]

        if (
            arrival is not None
            and arrival != active.campus_arrival_date
        ):
            errors["campus_arrival_date"] = [
                "Use the arrival recording or correction "
                "workflow to modify an existing placement."
            ]

        if errors:
            raise ValidationError(errors)

        values["record_pk"] = active.pk

        values["arrival"] = _serialize_value(
            active.campus_arrival_date,
        )

        return "SKIP", values, history

    if records:
        raise ValidationError({
            "campus_id": [
                "Campus placement history already exists for "
                "this academic year. Review the records first."
            ],
        })

    candidate = StudentAssignCampus(
        student=student,
        campus=campus,
        academic_year=year,
        start_date=data["campus_start_date"],
        campus_arrival_date=data["campus_arrival_date"],
        status=StudentAssignCampus.AssignmentStatus.ACTIVE,
    )

    _validate_candidate(candidate)

    return "CREATE", values, history


@sensitive_variables()
def _build_academic_plan(row, student, account):
    """
    Prepare both academic operations and their reviewed state.

    Return the plan together with the validated domain inputs.
    Model instances are used internally and are not persisted
    directly into JSON import payloads.
    """
    _validate_account("students", account)

    identifier = _validate_identifier(
        "students",
        row.values,
    )

    data = _clean_academic_row(row)

    year = data["academic_year"]
    program = data["program_code"]
    campus = data["campus_id"]

    (
        enrollment_action,
        enrollment_values,
        source,
        enrollment_history,
    ) = _plan_enrollment(student, data)

    (
        campus_action,
        campus_values,
        campus_history,
    ) = _plan_campus(student, data)

    building = data.get("building_id")
    if building:
        campus_values["building_id"] = building.pk
        placements = StudentBuildingPlacement.objects.filter(campus_placement__student=student).order_by("pk")
        campus_values["building_history"] = [
            _snapshot(row, ("pk", "campus_placement_id", "building_id", "start_date", "end_date", "updated_at"))
            for row in placements
        ]
        if campus_action == "SKIP":
            day = data["campus_start_date"]
            current = placements.effective_on(day).first()
            if current and current.building_id != building.pk:
                raise ValidationError({"building_id": ["Review the existing building placement before changing it."]})
            if not current:
                campus_action = "AUTHORIZE_BUILDING"
    state = {
        "student": _profile_state(
            "students",
            student,
            account,
        ),
        "building": _snapshot(building, ("pk", "campus_id", "is_active", "student_population", "gender_policy", "updated_at")),
        "academic_year": _academic_year_snapshot(year),
        "program": _snapshot(
            program,
            (
                "pk",
                "code",
                "name",
                "program_type",
                "degree_id",
                "major_id",
                "is_active",
                "updated_at",
            ),
        ),
        "campus": _snapshot(
            campus,
            (
                "pk",
                "code",
                "name",
                "university_id",
                "timezone",
                "is_active",
                "updated_at",
            ),
        ),
        "university": (
            _snapshot(
                campus.university,
                ("pk", "code", "is_active"),
            )
            if campus is not None
            else None
        ),
        "enrollment_history": enrollment_history,
        "campus_history": campus_history,
        "progression_source": _enrollment_snapshot(source),
        "source_year": (
            _academic_year_snapshot(source.academic_year)
            if source is not None
            else None
        ),
    }

    plan = AcademicUpdatePlan(
        row_number=row.number,
        identifier=identifier,
        student_pk=student.pk,
        academic_year_pk=year.pk,
        enrollment_action=enrollment_action,
        campus_action=campus_action,
        progression_source_pk=(
            source.pk if source is not None else None
        ),
        enrollment_values=enrollment_values,
        campus_values=campus_values,
        source_values=dict(row.values),
        expected_state=state,
    )

    return plan, data, source


@sensitive_variables()
def plan_academic_update(
    *,
    actor,
    row: ImportRow,
) -> AcademicUpdatePlan:
    """Prepare an existing student's academic additions."""
    _require_admin(actor)

    identifier = _validate_identifier(
        "students",
        row.values,
    )

    student = _get_profile(
        "students",
        identifier,
    )

    plan, _, _ = _build_academic_plan(
        row,
        student,
        student.user,
    )

    return plan


def _lock_academic_references(data, source):
    """
    Protect reviewed academic configuration until execution commits.

    The caller must already hold the student lock. Existing domain
    services reuse these shared reference locks during creation.
    """
    year = data["academic_year"]

    years = {year.pk: year}

    if source is not None:
        source_year = source.academic_year
        years[source_year.pk] = source_year

    for pk in sorted(years):
        AcademicYearService.lock_for_reference(
            years[pk],
            require_active=(pk == year.pk),
        )

    program = data["program_code"]

    if program is not None:
        ProgramService.lock_for_enrollment(program)

    campus = data["campus_id"]

    if campus is not None:
        # Follow the institutional hierarchy: university -> campus.
        university = get_locked_instance(
            University,
            campus.university_id,
            mode="shared",
        )

        locked_campus = get_locked_instance(
            Campus,
            campus.pk,
            mode="shared",
        )

        if (
            locked_campus.university_id != university.pk
            or not university.is_active
            or not locked_campus.is_active
        ):
            raise ConflictError(
                "The selected campus configuration has changed."
            )
    if data.get("building_id"):
        get_locked_instance(Building, data["building_id"].pk, mode="shared")


@sensitive_variables()
@transaction.atomic
def apply_academic_update(
    *,
    actor,
    plan: AcademicUpdatePlan,
):
    """
    Execute previously reviewed academic additions atomically.

    Reject a stale plan rather than silently creating a different
    academic record from the one the administrator approved.

    Enrollment and campus placement creation share the same outer
    transaction, so either both succeed or both roll back.
    """
    actor = _require_admin(
        actor,
        lock=True,
    )

    try:
        student = _get_profile(
            "students",
            plan.identifier,
            lock=True,
        )

        account = User.objects.select_for_update().get(
            pk=student.user_id,
        )

    except (ValidationError, User.DoesNotExist) as exc:
        raise ConflictError(
            "The reviewed student identity is no longer available."
        ) from exc

    if student.pk != plan.student_pk:
        raise ConflictError(
            "The institutional identifier now belongs "
            "to a different student."
        )

    row = ImportRow(
        number=plan.row_number,
        values=dict(plan.source_values),
    )

    try:
        preliminary, data, source = _build_academic_plan(
            row,
            student,
            account,
        )

        if preliminary != plan:
            raise ConflictError(
                "The academic import plan has changed. "
                "Validate the row again before continuing."
            )

        _lock_academic_references(
            data,
            source,
        )

        # Reload after acquiring the reference locks. This closes
        # the gap between initial validation and actual execution.
        refreshed, data, source = _build_academic_plan(
            row,
            student,
            account,
        )

    except (
        ValidationError,
        NotFoundError,
        Campus.DoesNotExist,
        University.DoesNotExist,
    ) as exc:
        raise ConflictError(
            "The reviewed academic information is no longer valid. "
            "Validate the import again before continuing."
        ) from exc

    if refreshed != plan:
        raise ConflictError(
            "Academic records or reference configuration "
            "changed after the preview was prepared."
        )

    return _apply_academic_changes(actor, student, refreshed, data, source)


def _apply_academic_changes(actor, student, refreshed, data, source):
    """Write academic additions after the caller locks and verifies the plan."""
    if not refreshed.has_changes:
        return student

    year = data["academic_year"]

    if refreshed.enrollment_action in {"CREATE", "PROGRESS"}:
        enrollment_data = {
            "actor": actor,
            "program": data["program_code"],
            "academic_year": year,
            "start_date": data["enrollment_start_date"],
            "year_of_study": data["year_of_study"],
            "expected_graduation_date": (
                data["expected_graduation_date"]
            ),
            "is_primary": True,
        }

        if refreshed.enrollment_action == "PROGRESS":
            EnrollmentService.create_progression(
                source_enrollment=source,
                **enrollment_data,
            )

        else:
            EnrollmentService.create_enrollment(
                student=student,
                require_active_year=True,
                **enrollment_data,
            )

    if refreshed.campus_action == "CREATE":
        CampusAssignmentService.assign_student(
            actor=actor,
            student=student,
            campus=data["campus_id"],
            building=data.get("building_id"),
            reason="Explicit building mapping in student import" if data.get("building_id") else "",
            academic_year=year,
            start_date=data["campus_start_date"],
            campus_arrival_date=data["campus_arrival_date"],
            expected_campus_timezone=data.get(
                "expected_campus_timezone",
            ),
        )

    elif refreshed.campus_action == "AUTHORIZE_BUILDING":
        BuildingPlacementService.authorize(
            actor=actor, student=student, building=data["building_id"], start_date=data["campus_start_date"],
            reason="Explicit building mapping in student import",
        )
    return student
