
"""Read-only planning for student and staff institutional imports."""

from collections import Counter
from dataclasses import dataclass, field, replace
from datetime import date, datetime
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from django.core.exceptions import (
    ValidationError as DjangoValidationError,
)
from django.db.models import Model
from django.utils import timezone
from django.utils.crypto import salted_hmac
from django.views.decorators.debug import sensitive_variables

from apps.accounts.models import User
from apps.core.exceptions import ValidationError

from apps.profiles.bulk_import.academic_updates import (
    AcademicUpdatePlan,
    _build_academic_plan,
)
from apps.profiles.bulk_import.academic_references import REFERENCE_COLUMNS, plan_reference
from apps.profiles.student.models.building_placement import StudentBuildingPlacement
from apps.profiles.bulk_import.defaults import is_blank
from apps.profiles.bulk_import.limits import DEFAULT_IMPORT_LIMITS
from apps.profiles.bulk_import.models import ImportBatch
from apps.profiles.bulk_import.references import ReferenceResolutionError, validate_reference_config
from apps.profiles.bulk_import.preparation import (
    prepare_creation_rows,
)
from apps.profiles.bulk_import.readiness import (
    AccommodationReadiness,
    assess_student_creation,
)
from apps.profiles.bulk_import.schema import (
    allowed_columns,
    normalize_kind,
)
from apps.profiles.bulk_import.tabular import ImportRow
from apps.profiles.bulk_import.updates import (
    ProfileUpdatePlan,
    STUDENT_ACADEMIC_FIELDS,
    _build_plan,
    _require_admin,
    _validate_account,
    _validate_identifier,
)

from apps.profiles.staff.models.staff_models import Staff
from apps.profiles.student.models.campus_assignment import (
    StudentAssignCampus,
)
from apps.profiles.student.models.student_models import Student


DUPLICATE_IDENTIFIER_MESSAGE = "This identifier appears multiple times in the import."
DUPLICATE_EMAIL_MESSAGE = "This email appears multiple times in the import."


@dataclass(frozen=True)
class PlannedImportRow:
    """
    Represent one fully classified institutional import row.

    Sensitive input and proposed changes are excluded from automatic
    representations. This object is intended for trusted server-side
    processing and must not be constructed from browser-submitted plans.
    """

    number: int
    identifier: str
    action: str = ""

    source_values: dict = field(
        default_factory=dict,
        repr=False,
    )

    creation_values: dict = field(
        default_factory=dict,
        repr=False,
    )

    creation_state: dict = field(
        default_factory=dict,
        repr=False,
    )

    profile_plan: ProfileUpdatePlan | None = field(
        default=None,
        repr=False,
    )

    academic_plan: AcademicUpdatePlan | None = field(
        default=None,
        repr=False,
    )

    readiness: AccommodationReadiness | None = None

    reference_context: dict | None = field(default=None, repr=False)
    academic_reference_plan: dict | None = field(default=None, repr=False)
    readiness_state: dict = field(
        default_factory=dict,
        repr=False,
    )

    errors: dict[str, list[str]] = field(
        default_factory=dict,
        repr=False,
    )

    warnings: list[str] = field(
        default_factory=list,
        repr=False,
    )

    credential_expected: bool = False

    @property
    def is_valid(self) -> bool:
        return (
            self.action in ImportBatchRowActions
            and not self.errors
        )


ImportBatchRowActions = frozenset({
    "CREATE",
    "UPDATE",
    "SKIP",
})


@dataclass(frozen=True)
class ImportPlan:
    """Summarize the outcome of planning a complete source roster."""

    kind: str
    operation_mode: str
    purpose: str
    expected_check_in: date | None

    rows: tuple[PlannedImportRow, ...] = field(
        repr=False,
    )

    @property
    def total_rows(self) -> int:
        return len(self.rows)

    @property
    def valid_rows(self) -> int:
        return sum(row.is_valid for row in self.rows)

    @property
    def invalid_rows(self) -> int:
        return self.total_rows - self.valid_rows

    def count_action(self, action: str) -> int:
        return sum(
            row.is_valid and row.action == action
            for row in self.rows
        )

    @property
    def ready_rows(self) -> int:
        return sum(
            row.is_valid
            and row.readiness is not None
            and row.readiness.ready is True
            for row in self.rows
        )


def _error_dict(exc) -> dict[str, list[str]]:
    """Normalize validation errors from Django and domain services."""
    if isinstance(exc, DjangoValidationError):
        if hasattr(exc, "error_dict"):
            value = exc.message_dict
        else:
            value = exc.messages

    else:
        value = exc.message

    if isinstance(value, dict):
        return {
            str(name): (
                [str(message) for message in messages]
                if isinstance(messages, (list, tuple))
                else [str(messages)]
            )
            for name, messages in value.items()
        }

    if isinstance(value, (list, tuple)):
        return {
            "__all__": [str(message) for message in value],
        }

    return {"__all__": [str(value)]}


def _identity_field(kind):
    return "student_id" if kind == "students" else "staff_id"


def _text_identifier(row, identity_field):
    value = row.values.get(identity_field)

    return value.strip() if isinstance(value, str) else ""


def _email_key(row):
    value = row.values.get("account_email")

    return value.strip().casefold() if isinstance(value, str) else ""


def _duplicate_values(values):
    """Return nonempty values that appear more than once."""
    counts = Counter(value for value in values if value)

    return {
        value
        for value, count in counts.items()
        if count > 1
    }


def _invalid_row(row, identifier, errors):
    """Preserve the original row for correction and reporting."""
    return PlannedImportRow(
        number=row.number,
        identifier=identifier,
        source_values=dict(row.values),
        errors=errors,
    )


def _reference_snapshot(instance):
    """Capture a reference identity and its reviewed configuration."""
    if instance is None:
        return None

    version = getattr(instance, "updated_at", None)

    result = {
        "pk": str(instance.pk),
        "version": version.isoformat() if version else None,
    }

    for name in (
        "code",
        "name",
        "is_active",
        "timezone",
        "start_date",
        "end_date",
        "status",
        "program_type",
        "university_id",
        "campus_id",
        "degree_id",
        "major_id",
        "building_id",
        "campus_placement_id",
        "student_population",
        "gender_policy",
    ):
        if hasattr(instance, name):
            value = getattr(instance, name)

            if isinstance(value, (date, datetime)):
                value = value.isoformat()

            result[name] = value

    return result


def _account_snapshot(account):
    """
    Capture the relevant legacy account state without retaining
    a password hash or any plaintext credential.
    """
    return {
        "pk": str(account.pk),
        "account_type": account.account_type,
        "account_status": account.accountStatus,
        "is_active": account.is_active,
        "is_claimed": account.is_claimed,
        "is_staff": account.is_staff,
        "is_superuser": account.is_superuser,
        "has_usable_password": account.has_usable_password(),
        "credential_state": salted_hmac(
            "profiles.bulk-import.reviewed-account", account.password, algorithm="sha256",
        ).hexdigest(),
        "last_login": (
            account.last_login.isoformat()
            if account.last_login else None
        ),
        "date_of_birth": (
            account.date_of_birth.isoformat()
            if account.date_of_birth else None
        ),
        "email": account.email or "",
    }


def _creation_account(kind, data):
    """
    Check account ownership without invoking credential repair.

    The existing CLI supports legacy orphan-account reconciliation.
    The web planner preserves the safe subset of that behavior:
    an orphan must be unclaimed, unused and active, and its
    identity information must match the supplied institutional record.
    """
    email = data.get("account_email")

    if not email:
        return None

    account = User.objects.filter(
        email__iexact=email,
    ).first()

    if account is None:
        return None

    _validate_account(kind, account)

    if (
        Student.objects.filter(user=account).exists()
        or Staff.objects.filter(user=account).exists()
    ):
        raise ValidationError({
            "account_email": [
                "This email belongs to another institutional profile."
            ],
        })

    if account.date_of_birth != data["date_of_birth"]:
        raise ValidationError({
            "date_of_birth": [
                "The existing account has a different date of birth."
            ],
        })

    if (
        not account.is_active
        or account.accountStatus != User.AccountStatus.ACTIVE
        or account.is_claimed
        or account.last_login is not None
    ):
        raise ValidationError({
            "account_email": [
                "The existing account requires individual "
                "administrative review before it can be linked."
            ],
        })

    return account


def _creation_snapshot(data, account):
    """Record validated creation inputs and reference identities."""
    values = {}

    for name, value in data.items():
        if isinstance(value, Model):
            values[name] = _reference_snapshot(value)

        elif isinstance(value, (date, datetime)):
            values[name] = value.isoformat()

        else:
            values[name] = value

    campus = data.get("campus_id")
    building = data.get("building_id")

    if building is not None:
        campus = building.campus

    return {
        "validated_values": values,
        "legacy_account": (
            _account_snapshot(account)
            if account is not None else None
        ),
        "campus": _reference_snapshot(campus),
        "university": (
            _reference_snapshot(campus.university)
            if campus is not None else None
        ),
    }


@sensitive_variables()
def _plan_creation(kind, row, prepared):
    """Complete creation preparation with identity conflict checks."""
    if not prepared.is_valid:
        return replace(
            _invalid_row(
                row,
                prepared.identifier,
                prepared.errors,
            ),
            readiness=prepared.readiness,
            warnings=prepared.warnings,
        )

    data = prepared.cleaned_data

    account = _creation_account(kind, data)

    if kind == "staff" and (
        data["role"] == Staff.Role.BUILDING_MANAGER
    ):
        if Staff.objects.filter(
            building=data["building_id"],
            role=Staff.Role.BUILDING_MANAGER,
            status=Staff.Status.ACTIVE,
        ).exists():
            raise ValidationError({
                "role": [
                    "An active building manager already exists."
                ],
            })

    credential_expected = (
        account is None
        or not account.has_usable_password()
    )

    warnings = list(prepared.warnings)

    if account is not None:
        warnings.append(
            "A matching unused legacy account will be linked."
        )

        if not credential_expected:
            warnings.append(
                "An existing usable temporary credential will be "
                "preserved. Use the credential reissue workflow "
                "if that credential is unavailable."
            )

    return PlannedImportRow(
        number=row.number,
        identifier=prepared.identifier,
        action="CREATE",
        source_values=dict(row.values),
        creation_values=dict(prepared.effective_values),
        creation_state=_creation_snapshot(data, account),
        academic_reference_plan=(
            plan_reference(row.values, formal_values=data) if kind == "students" else None
        ),
        readiness=prepared.readiness,
        warnings=warnings,
        credential_expected=credential_expected,
    )


def _existing_student_readiness(
    student,
    profile_plan,
    academic_plan,
    academic_data,
    expected_check_in,
):
    """
    Evaluate the proposed student state rather than only the current one.

    Explicit profile corrections and planned campus additions must be
    reflected in readiness. No institutional records are written.
    """
    changes = profile_plan.changes

    def effective(name, current):
        return changes.get(name, {}).get("after", current)

    placement = (
        StudentAssignCampus.objects.for_student(student)
        .covering_date(expected_check_in)
        .select_related("academic_year", "campus__university")
        .first()
    )
    existing = None
    campus = placement.campus if placement else None
    academic_year = placement.academic_year if placement else None
    placement_start = placement.start_date if placement else None
    if placement:
        existing = StudentBuildingPlacement.objects.effective_on(expected_check_in).filter(
            campus_placement=placement,
        ).select_related("building").first()
    building = existing.building if existing else None
    operation = academic_plan.campus_action if academic_plan else ""
    if operation == "CREATE":
        campus = academic_data["campus_id"]
        academic_year = academic_data["academic_year"]
        placement_start = academic_data["campus_start_date"]
        building = None
    if operation in {"CREATE", "AUTHORIZE_BUILDING"} and academic_data.get("building_id"):
        selected = academic_data["building_id"]
        building = None
        day = expected_check_in
        if day is None:
            try:
                day = timezone.localdate(timezone=ZoneInfo(academic_data["campus_id"].timezone))
            except (ZoneInfoNotFoundError, ValueError):
                day = None
        expected_parent = academic_plan.campus_values.get("record_pk")
        if (
            day is not None and academic_data["campus_start_date"] <= day
            and (operation == "CREATE" or (placement and placement.pk == expected_parent))
        ):
            building = selected
    elif operation == "SKIP" and academic_data.get("building_id") and (
        building is None or building.pk != academic_data["building_id"].pk
    ):
        building = None
    proposed = {
        "admission_status": effective(
            "admission_status",
            student.admission_status,
        ),
        "eligibility_status": effective(
            "eligibility_status",
            student.eligibility_status,
        ),
        "nationality": effective(
            "nationality",
            student.nationality.code,
        ),
        "gender_id": student.gender,
        "campus_id": campus,
        "building_id": building,
        "academic_year": academic_year,
        "campus_start_date": placement_start,
    }

    assessment = assess_student_creation(
        proposed,
        expected_check_in=expected_check_in,
    )

    blockers = {
        name: list(messages)
        for name, messages in assessment.blockers.items()
    }

    account = student.user

    if (
        not account.is_active
        or account.accountStatus != User.AccountStatus.ACTIVE
    ):
        blockers["account"] = [
            "The student's account is not active."
        ]

    elif not account.has_usable_password():
        blockers["account"] = [
            "The student's account has no usable credential. "
            "Review its credential state separately."
        ]

    readiness = AccommodationReadiness(
        ready=False if blockers else assessment.ready,
        blockers=blockers,
    )

    # Academic readiness may depend on records outside the explicit
    # academic update plan. Retain those reviewed references too.
    state = {
        "placement": _reference_snapshot(placement),
        "building_placement": _reference_snapshot(existing),
        "building": _reference_snapshot(building),
        "placement_start": (
            placement_start.isoformat()
            if placement_start else None
        ),
        "campus": _reference_snapshot(campus),
        "academic_year": _reference_snapshot(academic_year),
        "gender": _reference_snapshot(student.gender),
        "university": (
            _reference_snapshot(campus.university)
            if campus is not None else None
        ),
        "account_usable": account.has_usable_password(),
        "academic_operation": (
            academic_plan.campus_action
            if academic_plan is not None else ""
        ),
    }

    return readiness, state


@sensitive_variables()
def _plan_existing(
    *,
    kind,
    row,
    profile,
    operation_mode,
    purpose,
    expected_check_in,
    reference_config,
):
    """
    Plan personal and academic changes against one profile snapshot.

    Batch defaults are deliberately not accepted here.
    """

    identity_field = _identity_field(kind)

    academic_values = {}

    if kind == "students":
        academic_values = {
            name: value
            for name, value in row.values.items()
            if (
                name in STUDENT_ACADEMIC_FIELDS
                and not is_blank(value)
            )
        }

    personal_values = {
        name: value
        for name, value in row.values.items()
        if (
            kind != "students"
            or name not in (STUDENT_ACADEMIC_FIELDS | set(REFERENCE_COLUMNS))
        )
    }

    profile_plan = _build_plan(
        kind,
        ImportRow(row.number, personal_values),
        profile,
        profile.user,
    )

    academic_plan = None
    academic_data = None

    if academic_values:
        academic_values[identity_field] = (
            row.values[identity_field]
        )

        academic_plan, academic_data, _ = (
            _build_academic_plan(
                ImportRow(row.number, academic_values),
                profile,
                profile.user,
                profile_changes=profile_plan.changes,
                reference_config=reference_config,
            )
        )

    reference_plan = plan_reference(row.values, profile) if kind == "students" else None
    has_changes = (
        profile_plan.has_changes
        or bool(reference_plan and reference_plan["changes"])
        or (
            academic_plan is not None
            and academic_plan.has_changes
        )
    )

    errors = {}
    warnings = []
    readiness = None
    readiness_state = {}

    if (
        has_changes
        and operation_mode
        == ImportBatch.OperationMode.CREATE_ONLY
    ):
        errors["__all__"] = [
            "An existing profile requires changes. "
            "Use update or create-and-update mode."
        ]

    if kind == "students":
        readiness, readiness_state = (
            _existing_student_readiness(
                profile,
                profile_plan,
                academic_plan,
                academic_data,
                expected_check_in,
            )
        )

        if (
            purpose
            == ImportBatch.OnboardingPurpose.ACCOMMODATION_READY
        ):
            for name, messages in readiness.blockers.items():
                errors.setdefault(name, []).extend(messages)

        else:
            for name, messages in readiness.blockers.items():
                warnings.extend(
                    f"{name}: {message}"
                    for message in messages
                )

            if readiness.ready is None:
                warnings.append(
                    "Accommodation readiness requires "
                    "a target check-in date."
                )

    return PlannedImportRow(
        number=row.number,
        identifier=profile_plan.identifier,
        action=(
            ""
            if errors
            else "UPDATE" if has_changes else "SKIP"
        ),
        source_values=dict(row.values),
        profile_plan=profile_plan,
        academic_plan=academic_plan,
        academic_reference_plan=reference_plan,
        readiness=readiness,
        readiness_state=readiness_state,
        errors=errors,
        warnings=warnings,
        credential_expected=False,
    )


def _reject_competing_managers(plans):
    """Reject all new manager appointments competing for one building."""
    def manager_building(plan):
        if not plan.is_valid or plan.action != "CREATE":
            return None

        values = plan.creation_state.get(
            "validated_values",
            {},
        )

        if values.get("role") != Staff.Role.BUILDING_MANAGER:
            return None

        building = values.get("building_id")

        return building["pk"] if building else None

    duplicates = _duplicate_values(
        manager_building(plan)
        for plan in plans
    )

    return [
        replace(
            plan,
            action="",
            errors={
                "role": [
                    "Multiple records request the active building "
                    "manager position for the same building."
                ],
            },
            credential_expected=False,
        )
        if manager_building(plan) in duplicates
        else plan
        for plan in plans
    ]


@sensitive_variables()
def plan_import(
    *,
    actor,
    kind: str,
    operation_mode: str,
    rows: list[ImportRow],
    defaults: dict | None = None,
    purpose: str = ImportBatch.OnboardingPurpose.IDENTITY_ONLY,
    expected_check_in: date | None = None,
    reference_config: dict | None = None,
) -> ImportPlan:
    """
    Classify and validate a mapped institutional roster.

    This service performs no institutional database writes. It
    prepares independent row plans for later administrator approval
    and transactional execution.
    """
    actor = _require_admin(actor)

    kind = normalize_kind(kind)

    if operation_mode not in ImportBatch.OperationMode.values:
        raise ValidationError({
            "operation_mode": [
                "Select a valid import operation."
            ],
        })

    if not rows or len(rows) > DEFAULT_IMPORT_LIMITS.max_rows:
        raise ValidationError({
            "__all__": [
                "Supply a nonempty roster within the import row limit."
            ],
        })

    row_numbers = [row.number for row in rows]

    if (
        len(row_numbers) != len(set(row_numbers))
        or any(
            type(number) is not int or number < 2
            for number in row_numbers
        )
    ):
        raise ValidationError({
            "__all__": [
                "Invalid or duplicate source row numbers."
            ],
        })

    if (
        operation_mode == ImportBatch.OperationMode.UPDATE_ONLY
        and defaults
    ):
        raise ValidationError({
            "batch_defaults": [
                "Creation defaults cannot be applied to an "
                "update-only import."
            ],
        })

    try:
        university = validate_reference_config(kind, {} if reference_config is None else reference_config)
    except ReferenceResolutionError as exc:
        raise ValidationError({"university_context": [str(exc)]}) from exc

    # Validate batch configuration before processing existing or
    # new institutional identities.
    prepare_creation_rows(
        actor=actor,
        kind=kind,
        rows=[],
        defaults=defaults,
        purpose=purpose,
        expected_check_in=expected_check_in,
    )

    identity_field = _identity_field(kind)
    allowed = allowed_columns(kind)

    duplicate_ids = _duplicate_values(
        _text_identifier(row, identity_field)
        for row in rows
    )

    duplicate_emails = _duplicate_values(
        _email_key(row)
        for row in rows
    )

    identifiers = {
        _text_identifier(row, identity_field)
        for row in rows
        if _text_identifier(row, identity_field)
    }

    # Resolve the roster's authoritative identities in bulk rather
    # than performing a separate existence query for every row.
    if kind == "students":
        profiles = {
            profile.student_id: profile
            for profile in (
                Student.objects
                .filter(student_id__in=identifiers)
                .select_related("user", "gender")
            )
        }

        cross_role_ids = set(
            Staff.objects.filter(
                staff_id__in=identifiers,
            ).values_list("staff_id", flat=True)
        )

    else:
        profiles = {
            profile.staff_id: profile
            for profile in (
                Staff.objects
                .filter(staff_id__in=identifiers)
                .select_related("user", "gender")
            )
        }

        cross_role_ids = set(
            Student.objects.filter(
                student_id__in=identifiers,
            ).values_list("student_id", flat=True)
        )

    results = {}
    creation_rows = []

    for row in rows:
        identifier = _text_identifier(
            row,
            identity_field,
        )

        errors = {}

        if row.error:
            errors["__all__"] = [row.error]

        if set(row.values) - allowed:
            errors.setdefault("__all__", []).append(
                "The row contains unsupported import fields."
            )

        try:
            _validate_identifier(kind, row.values)

        except ValidationError as exc:
            errors.update(_error_dict(exc))

        if identifier in duplicate_ids:
            errors[identity_field] = [
                DUPLICATE_IDENTIFIER_MESSAGE
            ]

        if _email_key(row) in duplicate_emails:
            errors["account_email"] = [
                DUPLICATE_EMAIL_MESSAGE
            ]

        if identifier in cross_role_ids:
            errors.setdefault(identity_field, []).append(
                "This identifier belongs to another account type."
            )

        if errors:
            results[row.number] = _invalid_row(
                row,
                identifier,
                errors,
            )
            continue

        profile = profiles.get(identifier)

        if profile is None:
            if (
                operation_mode
                == ImportBatch.OperationMode.UPDATE_ONLY
            ):
                results[row.number] = _invalid_row(
                    row,
                    identifier,
                    {
                        identity_field: [
                            "No existing profile matches this ID."
                        ],
                    },
                )

            else:
                creation_rows.append(row)

            continue

        try:
            results[row.number] = _plan_existing(
                kind=kind,
                row=row,
                profile=profile,
                operation_mode=operation_mode,
                purpose=purpose,
                expected_check_in=expected_check_in,
                reference_config=reference_config,
            )

        except (ValidationError, DjangoValidationError) as exc:
            results[row.number] = _invalid_row(
                row,
                identifier,
                _error_dict(exc),
            )

    # Call creation preparation once for all new records. This also
    # validates batch configuration when there are no creation rows.
    prepared_rows = prepare_creation_rows(
        actor=actor,
        kind=kind,
        rows=creation_rows,
        defaults=defaults,
        purpose=purpose,
        expected_check_in=expected_check_in,
        reference_config=reference_config,
    )

    for row, prepared in zip(
        creation_rows,
        prepared_rows,
        strict=True,
    ):
        try:
            results[row.number] = _plan_creation(
                kind,
                row,
                prepared,
            )

        except (ValidationError, DjangoValidationError) as exc:
            results[row.number] = _invalid_row(
                row,
                prepared.identifier,
                _error_dict(exc),
            )

    plans = [
        results[row.number]
        for row in rows
    ]

    if university:
        context_snapshot = _reference_snapshot(university)
        plans = [
            replace(plan, reference_context=context_snapshot)
            for plan in plans
        ]

    if kind == "staff":
        plans = _reject_competing_managers(plans)

    return ImportPlan(
        kind=kind,
        operation_mode=operation_mode,
        purpose=purpose,
        expected_check_in=expected_check_in,
        rows=tuple(plans),
    )
