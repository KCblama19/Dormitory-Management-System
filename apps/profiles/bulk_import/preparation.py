
"""Read-only preparation of institutional profile creation candidates."""

from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime

from django.core.exceptions import ValidationError

from apps.core.exceptions import PermissionDenied
from apps.core.policies import AcademicPolicy

from apps.profiles.bulk_import.defaults import (
    apply_creation_defaults,
    validate_batch_defaults,
)
from apps.profiles.bulk_import.forms import (
    StaffImportRowForm,
    StudentImportRowForm,
)
from apps.profiles.bulk_import.models import ImportBatch
from apps.profiles.bulk_import.readiness import (
    AccommodationReadiness,
    assess_student_creation,
)
from apps.profiles.student.services.building_placement_service import assess_building_compatibility
from apps.profiles.bulk_import.references import (
    resolve_row_references,
)
from apps.profiles.bulk_import.schema import (
    allowed_columns,
    normalize_kind,
)
from apps.profiles.bulk_import.tabular import ImportRow

from apps.profiles.student.models.program import Program


DATE_FIELDS = frozenset({
    "date_of_birth",
    "enrollment_start_date",
    "expected_graduation_date",
    "campus_start_date",
})


@dataclass(frozen=True)
class PreparedCreationRow:
    """
    A read-only preparation result for a proposed new profile.

    Effective values retain source reference codes for later
    revalidation. Cleaned data contains Django model instances
    and is intended for in-memory use only.
    """

    number: int
    identifier: str

    effective_values: dict = field(
        default_factory=dict,
        repr=False,
    )

    cleaned_data: dict | None = field(
        default=None,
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

    readiness: AccommodationReadiness | None = None

    @property
    def is_valid(self) -> bool:
        """Report preparation validity, not final import approval."""
        return (
            self.cleaned_data is not None
            and not self.errors
        )


def _identifier(
    row: ImportRow,
    identity_field: str,
) -> str:
    value = row.values.get(identity_field)

    if not isinstance(value, str):
        return ""

    return value.strip()


def _validate_source_types(
    values: dict,
    identity_field: str,
) -> dict[str, list[str]]:
    """
    Reject malformed types before passing data to Django forms.

    Excel values do not always have the types expected by ordinary
    HTML form fields.
    """
    errors = {}

    identifier = values.get(identity_field)

    if (
        identifier is not None
        and not isinstance(identifier, str)
    ):
        errors[identity_field] = [
            "Institutional identifiers must be supplied as text."
        ]

    for name in DATE_FIELDS:
        value = values.get(name)

        if (
            value is not None
            and not isinstance(value, (str, date))
        ):
            errors[name] = [
                "Enter a calendar date in YYYY-MM-DD format."
            ]

    for name in (
        "gender_id",
        "campus_id",
        "building_id",
        "year_of_study",
    ):
        value = values.get(name)

        if isinstance(value, bool):
            errors[name] = [
                "A boolean value is not valid for this field."
            ]

        elif isinstance(value, (date, datetime)):
            errors[name] = [
                "Enter a value in the expected field format."
            ]

    return errors


def _validate_creation_constraints(
    kind: str,
    data: dict,
) -> dict[str, list[str]]:
    """
    Check additional model and reference rules without writing data.

    The real provisioning and academic services remain responsible
    for authorization, identity conflicts and transactional validation.
    """
    errors = {}

    gender = data.get("gender_id")

    if gender is not None and not gender.is_active:
        errors["gender_id"] = [
            "Select an active gender reference."
        ]

    if kind == "staff":
        building = data.get("building_id")

        if building is not None and (
            not building.is_active
            or not building.campus.is_active
            or not building.campus.university.is_active
        ):
            errors["building_id"] = [
                "Select an operational building."
            ]

        return errors

    campus = data.get("campus_id")

    if campus is not None and (
        not campus.is_active
        or not campus.university.is_active
    ):
        errors["campus_id"] = [
            "Select an operational campus."
        ]

    # Identity-only imports may omit housing authorization, but
    # any explicitly supplied building must still be compatible.
    building = data.get("building_id")

    compatibility_errors = assess_building_compatibility(
        building=building,
        campus=campus,
        nationality=data.get("nationality"),
        gender=gender,
    )

    if compatibility_errors:
        errors["building_id"] = compatibility_errors


    program = data.get("program_code")
    year_of_study = data.get("year_of_study")

    if year_of_study is not None:
        if year_of_study > 32767:
            errors["year_of_study"] = [
                "Year of study exceeds the supported range."
            ]

        elif (
            program is not None
            and program.program_type
            == Program.ProgramType.LANGUAGE
        ):
            errors["year_of_study"] = [
                "Leave year of study blank for language programs."
            ]

    enrollment_start = data.get(
        "enrollment_start_date",
    )

    expected_graduation = data.get(
        "expected_graduation_date",
    )

    if (
        enrollment_start is not None
        and expected_graduation is not None
        and expected_graduation <= enrollment_start
    ):
        errors["expected_graduation_date"] = [
            "Expected graduation must be after enrollment starts."
        ]

    return errors


def _prepare_row(
    *,
    kind: str,
    row: ImportRow,
    defaults: dict,
    purpose: str,
    expected_check_in: date | None,
    duplicate_identifiers: set[str],
    reference_config: dict | None,
) -> PreparedCreationRow:
    """Prepare one creation candidate without modifying the database."""
    identity_field = (
        "student_id"
        if kind == "students"
        else "staff_id"
    )

    identifier = _identifier(
        row,
        identity_field,
    )

    preliminary_errors = {}

    if row.error:
        preliminary_errors["__all__"] = [
            row.error,
        ]

    if identifier in duplicate_identifiers:
        preliminary_errors[identity_field] = [
            "This identifier appears multiple times in the import."
        ]

    if set(row.values) - allowed_columns(kind):
        preliminary_errors.setdefault(
            "__all__",
            [],
        ).append(
            "The row contains unsupported import fields."
        )

    if preliminary_errors:
        return PreparedCreationRow(
            number=row.number,
            identifier=identifier,
            errors=preliminary_errors,
        )

    effective_values = apply_creation_defaults(
        kind,
        row.values,
        defaults,
        purpose=purpose,
    )

    errors = _validate_source_types(
        effective_values,
        identity_field,
    )

    if errors:
        return PreparedCreationRow(
            number=row.number,
            identifier=identifier,
            effective_values=effective_values,
            errors=errors,
        )

    resolved = resolve_row_references(
        kind,
        ImportRow(
            number=row.number,
            values=effective_values,
        ),
        reference_config=reference_config,
        default_building=defaults.get("building_id") if kind == "students" else None,
        require_building=purpose == ImportBatch.OnboardingPurpose.ACCOMMODATION_READY,
    )

    if resolved.error:
        return PreparedCreationRow(
            number=row.number,
            identifier=identifier,
            effective_values=effective_values,
            errors={
                "__all__": [resolved.error],
            },
        )

    form_class = (
        StudentImportRowForm
        if kind == "students"
        else StaffImportRowForm
    )

    form = form_class(resolved.values)

    if not form.is_valid():
        return PreparedCreationRow(
            number=row.number,
            identifier=identifier,
            effective_values=effective_values,
            errors={
                name: list(messages)
                for name, messages in form.errors.items()
            },
        )

    cleaned_data = form.cleaned_data

    errors = _validate_creation_constraints(
        kind,
        cleaned_data,
    )

    readiness = None
    warnings = []

    if kind == "students":
        readiness = assess_student_creation(
            cleaned_data,
            expected_check_in=expected_check_in,
        )

        if (
            purpose
            == ImportBatch.OnboardingPurpose.ACCOMMODATION_READY
        ):
            # Readiness requirements are blocking errors for
            # explicitly accommodation-ready imports.
            for name, messages in readiness.blockers.items():
                existing = errors.setdefault(name, [])

                for message in messages:
                    if message not in existing:
                        existing.append(message)

        else:
            # Identity-only imports may proceed despite missing
            # housing prerequisites.
            for name, messages in readiness.blockers.items():
                warnings.extend(
                    f"{name}: {message}"
                    for message in messages
                )

            if readiness.ready is None:
                warnings.append(
                    "Accommodation readiness cannot be fully "
                    "assessed without a target check-in date."
                )

    return PreparedCreationRow(
        number=row.number,
        identifier=identifier,
        effective_values=effective_values,
        cleaned_data=(
            cleaned_data
            if not errors
            else None
        ),
        errors=errors,
        warnings=warnings,
        readiness=readiness,
    )


def prepare_creation_rows(
    *,
    actor,
    kind: str,
    rows: list[ImportRow],
    defaults: dict | None = None,
    purpose: str = ImportBatch.OnboardingPurpose.IDENTITY_ONLY,
    expected_check_in: date | None = None,
    reference_config: dict | None = None,
) -> list[PreparedCreationRow]:
    """
    Validate proposed new institutional profiles without provisioning.

    This is the creation-preparation component of the forthcoming
    import planner. It does not classify existing profiles, reconcile
    accounts, generate credentials or approve a batch for execution.

    Callers must use the update planner for existing records.
    """
    if not AcademicPolicy.is_global_admin(actor):
        raise PermissionDenied(
            "Only active global administrators can prepare imports."
        )

    kind = normalize_kind(kind)

    if purpose not in ImportBatch.OnboardingPurpose.values:
        raise ValidationError({
            "onboarding_purpose": [
                "Select a valid onboarding purpose."
            ],
        })

    if expected_check_in is not None and (
        not isinstance(expected_check_in, date)
        or isinstance(expected_check_in, datetime)
    ):
        raise ValidationError({
            "expected_check_in": [
                "Expected check-in must be a calendar date."
            ],
        })

    if (
        purpose
        == ImportBatch.OnboardingPurpose.ACCOMMODATION_READY
    ):
        if kind != "students":
            raise ValidationError({
                "onboarding_purpose": [
                    "Accommodation-ready onboarding "
                    "applies only to students."
                ],
            })

        if expected_check_in is None:
            raise ValidationError({
                "expected_check_in": [
                    "A target check-in date is required."
                ],
            })

    validated_defaults = validate_batch_defaults(
        kind,
        defaults if defaults is not None else {},
    )

    identity_field = (
        "student_id"
        if kind == "students"
        else "staff_id"
    )

    identifiers = Counter(
        identifier
        for row in rows
        if (
            identifier := _identifier(
                row,
                identity_field,
            )
        )
    )

    duplicates = {
        identifier
        for identifier, count in identifiers.items()
        if count > 1
    }

    return [
        _prepare_row(
            kind=kind,
            row=row,
            defaults=validated_defaults,
            purpose=purpose,
            expected_check_in=expected_check_in,
            duplicate_identifiers=duplicates,
            reference_config=reference_config,
        )
        for row in rows
    ]
