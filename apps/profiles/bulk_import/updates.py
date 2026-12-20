
"""Plan and apply authorized institutional profile corrections."""

import hashlib
import json

from dataclasses import dataclass, field
from datetime import date

from django import forms
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction
from django.views.decorators.debug import sensitive_variables

from apps.accounts.models import User
from apps.core.db.locking import get_locked_instance
from apps.core.exceptions import (
    ConflictError,
    PermissionDenied,
    ValidationError,
)
from apps.core.models.gender_model import Gender
from apps.core.policies import AcademicPolicy

from apps.profiles.bulk_import.defaults import is_blank
from apps.profiles.bulk_import.forms import (
    StaffImportRowForm,
    StudentImportRowForm,
)
from apps.profiles.bulk_import.references import (
    resolve_row_references,
)
from apps.profiles.bulk_import.schema import (
    allowed_columns,
    normalize_kind,
)
from apps.profiles.bulk_import.tabular import ImportRow

from apps.profiles.staff.models.staff_models import Staff
from apps.profiles.staff.services.staff_service import StaffService

from apps.profiles.student.models.student_models import Student
from apps.profiles.student.services.student_service import StudentService


NAME_FIELDS = (
    "first_name",
    "middle_name",
    "last_name",
)

STUDENT_UPDATE_FIELDS = frozenset({
    *NAME_FIELDS,
    "nationality",
    "bio",
    "admission_status",
    "eligibility_status",
})

STAFF_UPDATE_FIELDS = frozenset({
    *NAME_FIELDS,
    "gender_id",
})

STUDENT_ACADEMIC_FIELDS = frozenset({
    "academic_year",
    "program_code",
    "year_of_study",
    "enrollment_start_date",
    "expected_graduation_date",
    "university_code",
    "campus_code",
    "campus",
    "building",
    "building_code",
    "campus_id",
    "building_id",
    "campus_start_date",
    "campus_arrival_date",
})

ADMISSION_ACTIONS = {
    Student.AdmissionStatus.ACCEPTED: "accept",
    Student.AdmissionStatus.REJECTED: "reject",
    Student.AdmissionStatus.WITHDRAWN: "withdraw",
}


@dataclass(frozen=True)
class ProfileUpdatePlan:
    """
    Represent a reviewed profile correction.

    Plans are server-side data. They must not be reconstructed from
    arbitrary browser-submitted before-and-after values.
    """

    kind: str
    row_number: int
    identifier: str
    profile_pk: int

    expected_state: str = field(repr=False)

    source_values: dict = field(repr=False)
    changes: dict = field(repr=False)

    @property
    def has_changes(self) -> bool:
        return bool(self.changes)

    @property
    def planned_action(self) -> str:
        return "UPDATE" if self.has_changes else "SKIP"


def _require_admin(actor, *, lock=False) -> User:
    """Verify the administrator against the current database state."""
    if actor is None or not AcademicPolicy.is_global_admin(actor):
        raise PermissionDenied(
            "Only active global administrators can update imports."
        )

    queryset = User.objects.all()

    if lock:
        queryset = queryset.select_for_update()

    try:
        current_actor = queryset.get(pk=actor.pk)

    except User.DoesNotExist as exc:
        raise PermissionDenied(
            "The administrator account no longer exists."
        ) from exc

    if not AcademicPolicy.is_global_admin(current_actor):
        raise PermissionDenied(
            "Administrative import authority has changed."
        )

    return current_actor


def _identity_field(kind: str) -> str:
    return "student_id" if kind == "students" else "staff_id"


def _validate_identifier(kind: str, values: dict) -> str:
    """Preserve institutional IDs as exact textual identifiers."""
    name = _identity_field(kind)
    value = values.get(name)

    if (
        not isinstance(value, str)
        or not value.strip()
        or len(value.strip()) > 10
    ):
        raise ValidationError({
            name: [
                "Supply an institutional ID containing "
                "between 1 and 10 characters."
            ],
        })

    return value.strip()


def _get_profile(kind, identifier, *, lock=False):
    """Resolve an existing profile by its authoritative identity."""
    if kind == "students":
        model = Student

        if Staff.objects.filter(
            staff_id=identifier,
        ).exists():
            raise ValidationError({
                "student_id": [
                    "This identifier belongs to a staff member."
                ],
            })

    else:
        model = Staff

        if Student.objects.filter(
            student_id=identifier,
        ).exists():
            raise ValidationError({
                "staff_id": [
                    "This identifier belongs to a student."
                ],
            })

    queryset = model.objects.all()

    if lock:
        # Lock only the profile here. Its linked account is locked
        # separately, preserving the established profile -> User order.
        queryset = queryset.select_for_update()

    else:
        queryset = queryset.select_related("user")

    try:
        return queryset.get(
            **{_identity_field(kind): identifier},
        )

    except model.DoesNotExist as exc:
        raise ValidationError({
            _identity_field(kind): [
                "No existing profile matches this identifier."
            ],
        }) from exc


def _validate_account(kind, account):
    """Reject inconsistent or privileged institutional identities."""
    expected_type = (
        User.AccountType.STUDENT
        if kind == "students"
        else User.AccountType.STAFF
    )

    if (
        account.account_type != expected_type
        or account.is_superuser
        or account.is_staff
    ):
        raise ValidationError({
            "account": [
                "The linked account has an invalid "
                "institutional identity configuration."
            ],
        })


def _profile_state(kind, profile, account) -> str:
    """
    Fingerprint the reviewed institutional state.

    Include account fields that affect identity verification and
    profile fields that affect administrative corrections.

    Password hashes and temporary credentials are deliberately excluded.
    """
    state = {
        "profile_pk": str(profile.pk),
        "identifier": getattr(
            profile,
            _identity_field(kind),
        ),
        "user_pk": str(account.pk),
        "profile_version": profile.updated_at.isoformat(),
        "account_type": account.account_type,
        "account_status": account.accountStatus,
        "account_active": account.is_active,
        "account_claimed": account.is_claimed,
        "account_privileged": (
            account.is_staff or account.is_superuser
        ),
        "date_of_birth": (
            account.date_of_birth.isoformat()
            if account.date_of_birth
            else None
        ),
        "email": account.email or "",
        "gender_id": profile.gender_id,
    }

    for name in NAME_FIELDS:
        state[name] = getattr(profile, name)

    if kind == "students":
        state.update({
            "nationality": profile.nationality.code,
            "bio": profile.bio,
            "admission_status": profile.admission_status,
            "eligibility_status": profile.eligibility_status,
        })

    else:
        state.update({
            "building_id": profile.building_id,
            "role": profile.role,
            "status": profile.status,
        })

    serialized = json.dumps(
        state,
        sort_keys=True,
        ensure_ascii=False,
        separators=(",", ":"),
    )

    return hashlib.sha256(
        serialized.encode("utf-8"),
    ).hexdigest()


def _clean_value(form_class, name, value):
    """Validate one explicit value using the existing import field."""
    form_field = form_class.base_fields[name]

    if isinstance(form_field, forms.DateField):
        valid_type = isinstance(value, (str, date))

    elif isinstance(form_field, forms.ModelChoiceField):
        valid_type = (
            isinstance(value, (str, int))
            and not isinstance(value, bool)
        )

    else:
        valid_type = isinstance(value, str)

    if not valid_type:
        raise ValidationError({
            name: ["Supply a value in the expected field format."],
        })

    try:
        return form_field.clean(value)

    except DjangoValidationError as exc:
        raise ValidationError({
            name: exc.messages,
        }) from exc


def _validate_source(kind, row):
    """
    Reject unsupported fields and incomplete source records.

    Academic additions will be handled by the dedicated academic
    planner, rather than by a generic profile correction operation.
    """
    if row.error:
        raise ValidationError({
            "__all__": [row.error],
        })

    if set(row.values) - allowed_columns(kind):
        raise ValidationError({
            "__all__": [
                "The row contains unsupported import fields."
            ],
        })

    if kind == "students":
        supplied_academic_fields = {
            name
            for name in STUDENT_ACADEMIC_FIELDS
            if not is_blank(row.values.get(name))
        }

        if supplied_academic_fields:
            raise ValidationError({
                "__all__": [
                    "Academic fields require the academic "
                    "record import workflow."
                ],
            })


@sensitive_variables()
def _build_plan(kind, row, profile, account):
    """Build the proposed changes without writing institutional data."""
    _validate_source(kind, row)
    _validate_account(kind, account)

    identifier = _validate_identifier(
        kind,
        row.values,
    )

    # Blank values are omissions, not requests to erase existing data.
    supplied = {
        name: value
        for name, value in row.values.items()
        if not is_blank(value)
    }

    resolved = resolve_row_references(
        kind,
        ImportRow(
            number=row.number,
            values=supplied,
        ),
    )

    if resolved.error:
        raise ValidationError({
            "__all__": [resolved.error],
        })

    form_class = (
        StudentImportRowForm
        if kind == "students"
        else StaffImportRowForm
    )

    allowed_updates = (
        STUDENT_UPDATE_FIELDS
        if kind == "students"
        else STAFF_UPDATE_FIELDS
    )

    changes = {}
    errors = {}

    protected_values = {
        "date_of_birth": account.date_of_birth,
        "account_email": account.email or "",
    }

    if kind == "students":
        protected_values["gender_id"] = profile.gender_id

    else:
        protected_values.update({
            "building_id": profile.building_id,
            "role": profile.role,
        })

    # A full institutional roster may contain protected fields.
    # Accept matching values, but reject attempted modifications.
    for name, current_value in protected_values.items():
        if name not in resolved.values:
            continue

        value = _clean_value(
            form_class,
            name,
            resolved.values[name],
        )

        if isinstance(value, (Gender,)):
            value = value.pk

        elif isinstance(
            form_class.base_fields[name],
            forms.ModelChoiceField,
        ):
            value = value.pk

        if name == "account_email":
            matches = (
                value.casefold()
                == current_value.casefold()
            )

        else:
            matches = value == current_value

        if not matches:
            errors[name] = [
                "This protected field cannot be changed "
                "through bulk profile updates."
            ]

    for name in sorted(allowed_updates):
        if name not in resolved.values:
            continue

        value = _clean_value(
            form_class,
            name,
            resolved.values[name],
        )

        if name == "gender_id":
            if not value.is_active:
                errors[name] = [
                    "Select an active gender reference."
                ]
                continue

            value = value.pk

        if name == "nationality":
            current_value = profile.nationality.code
            value = str(value).upper()

        else:
            current_value = getattr(profile, name)

        if current_value == value:
            continue

        if name == "admission_status":
            action = ADMISSION_ACTIONS.get(value)

            if (
                action is None
                or not StudentService.can_transition_admission(
                    student=profile,
                    action=action,
                )
            ):
                errors[name] = [
                    "The requested admission transition "
                    "is not permitted."
                ]
                continue

        changes[name] = {
            "before": current_value,
            "after": value,
        }

    if errors:
        raise ValidationError(errors)

    return ProfileUpdatePlan(
        kind=kind,
        row_number=row.number,
        identifier=identifier,
        profile_pk=profile.pk,
        expected_state=_profile_state(
            kind,
            profile,
            account,
        ),
        source_values=dict(row.values),
        changes=changes,
    )


@sensitive_variables()
def plan_profile_update(
    *,
    actor,
    kind: str,
    row: ImportRow,
) -> ProfileUpdatePlan:
    """Prepare one existing-profile correction without database writes."""
    _require_admin(actor)

    kind = normalize_kind(kind)

    _validate_source(kind, row)

    identifier = _validate_identifier(
        kind,
        row.values,
    )

    profile = _get_profile(
        kind,
        identifier,
    )

    return _build_plan(
        kind,
        row,
        profile,
        profile.user,
    )


def _apply_student_changes(actor, student, changes):
    """Delegate student corrections to established domain services."""
    personal_fields = {
        *NAME_FIELDS,
        "nationality",
        "bio",
    }

    personal_changes = {
        name: change["after"]
        for name, change in changes.items()
        if name in personal_fields
    }

    if personal_changes:
        # StudentService requires the biography argument. Preserve
        # its existing value when biography is not being changed.
        personal_changes.setdefault(
            "bio",
            student.bio,
        )

        student = StudentService.update_profile(
            actor=actor,
            student=student,
            **personal_changes,
        )

    if "admission_status" in changes:
        target = changes["admission_status"]["after"]

        operation = {
            Student.AdmissionStatus.ACCEPTED:
                StudentService.accept_student,

            Student.AdmissionStatus.REJECTED:
                StudentService.reject_student,

            Student.AdmissionStatus.WITHDRAWN:
                StudentService.withdraw_student,
        }[target]

        student = operation(
            actor=actor,
            student=student,
        )

    if "eligibility_status" in changes:
        change = changes["eligibility_status"]

        student = StudentService.set_eligibility(
            actor=actor,
            student=student,
            eligibility_status=change["after"],
            expected_eligibility_status=change["before"],
        )

    return student


def _apply_staff_changes(actor, staff, changes):
    """Correct staff personal information without changing responsibility."""
    values = {
        name: (
            changes[name]["after"]
            if name in changes
            else getattr(staff, name)
        )
        for name in NAME_FIELDS
    }

    gender = staff.gender

    if "gender_id" in changes:
        gender_id = changes["gender_id"]["after"]

        try:
            gender = get_locked_instance(
                Gender,
                gender_id,
                mode="shared",
            )

        except Gender.DoesNotExist as exc:
            raise ConflictError(
                "The selected gender reference no longer exists."
            ) from exc

        if not gender.is_active:
            raise ConflictError(
                "The selected gender reference is no longer active."
            )

    return StaffService.update_staff(
        actor=actor,
        staff=staff,
        gender=gender,
        **values,
    )


@sensitive_variables()
@transaction.atomic
def apply_profile_update(
    *,
    actor,
    plan: ProfileUpdatePlan,
):
    """
    Apply a previously reviewed correction in one transaction.

    The execution service rechecks authority, locks the institutional
    identity, rebuilds the plan and rejects stale or modified previews.

    A failure in any domain operation rolls back the entire row.
    """
    actor = _require_admin(
        actor,
        lock=True,
    )

    kind = normalize_kind(plan.kind)

    try:
        profile = _get_profile(
            kind,
            plan.identifier,
            lock=True,
        )

        account = User.objects.select_for_update().get(
            pk=profile.user_id,
        )

    except (ValidationError, User.DoesNotExist) as exc:
        raise ConflictError(
            "The reviewed institutional identity "
            "is no longer available."
        ) from exc

    if profile.pk != plan.profile_pk:
        raise ConflictError(
            "The institutional identifier now belongs "
            "to a different profile."
        )

    current_state = _profile_state(
        kind,
        profile,
        account,
    )

    if current_state != plan.expected_state:
        raise ConflictError(
            "The profile or account has changed since validation. "
            "Validate the import again before applying this row."
        )

    try:
        refreshed_plan = _build_plan(
            kind,
            ImportRow(
                number=plan.row_number,
                values=dict(plan.source_values),
            ),
            profile,
            account,
        )

    except ValidationError as exc:
        raise ConflictError(
            "The reviewed correction is no longer valid. "
            "Validate the import again."
        ) from exc

    if (
        refreshed_plan.identifier != plan.identifier
        or refreshed_plan.changes != plan.changes
    ):
        raise ConflictError(
            "The proposed changes no longer match "
            "the reviewed import plan."
        )

    # Do not invoke a write service for an unchanged profile.
    # This also preserves its existing updated_at timestamp.
    if not refreshed_plan.has_changes:
        return profile

    if kind == "students":
        return _apply_student_changes(
            actor,
            profile,
            refreshed_plan.changes,
        )

    return _apply_staff_changes(
        actor,
        profile,
        refreshed_plan.changes,
    )
