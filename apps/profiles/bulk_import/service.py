"""Transactional onboarding of student and staff rosters."""

from contextlib import nullcontext
from dataclasses import dataclass, field
from typing import Literal
from django.views.decorators.debug import sensitive_variables
from collections import Counter

from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import IntegrityError, transaction
from apps.accounts.utils.credentials import generate_temporary_password
from apps.core.db.identity_locks import lock_institutional_identifier
from apps.profiles.provisioning.service import IdentityProvisioningService

from apps.accounts.models import User
from apps.core.exceptions import DomainError, PermissionDenied, ValidationError
from apps.core.policies import AcademicPolicy
from apps.profiles.bulk_import.forms import StaffImportRowForm, StudentImportRowForm
from apps.profiles.bulk_import.tabular import ImportRow
from apps.profiles.staff.models.staff_models import Staff
from apps.profiles.staff.services.staff_service import StaffService
from apps.profiles.student.models.student_models import Student
from apps.profiles.student.services.campus_assignment_service import CampusAssignmentService
from apps.profiles.student.services.enrollment_service import EnrollmentService
from apps.profiles.student.services.student_service import StudentService


ImportKind = Literal["students", "staff"]
ResultStatus = Literal["created", "updated", "skipped", "failed", "would_create", "would_update"]
ROW_FORMS = {"students": StudentImportRowForm, "staff": StaffImportRowForm}


@dataclass(frozen=True)
class ImportResult:
    """Represent the outcome of an institutional roster row."""

    row: int
    status: ResultStatus
    identifier: str = ""
    message: str = ""

    # Credentials are excluded from the automatic representation
    # to reduce accidental disclosure through debugging and logging.
    temporary_password: str = field(
        default="",
        repr=False,
    )


@dataclass(frozen=True)
class _RowOutcome:
    """
    Represent a completed row operation and any newly issued credential.

    Plaintext credentials must only be accessed by an explicitly
    authorized credential delivery workflow.
    """

    status: ResultStatus

    temporary_password: str = field(
        default="",
        repr=False,
    )

def _get_row_identifier(
    row: ImportRow,
    identity_field: str,
) -> str:
    """
    Retrieve an institutional identifier without coercing numeric values.

    Institutional identifiers are strings. Converting an Excel number
    into a string cannot recover leading zeroes that may have been lost.
    """
    value = row.values.get(identity_field)

    if not isinstance(value, str):
        return ""

    return value.strip()


def _find_duplicate_identifiers(
    rows: list[ImportRow],
    identity_field: str,
) -> set[str]:
    """
    Find identifiers appearing more than once in an import.

    Include identifiable invalid rows so a malformed duplicate cannot
    cause another occurrence to be accepted as the authoritative record.
    """
    counts = Counter(
        identifier
        for row in rows
        if (
            identifier := _get_row_identifier(
                row,
                identity_field,
            )
        )
    )

    return {
        identifier
        for identifier, count in counts.items()
        if count > 1
    }
    
    
class ProfilesImportService:
    """Use existing Account, Student, Staff, and academic services per row."""

    @staticmethod
    @sensitive_variables()
    def run(
        *,
        actor: User,
        kind: ImportKind,
        rows: list[ImportRow],
        dry_run: bool = False,
    ) -> list[ImportResult]:
        """
        Process institutional records using row-level transactions.

        Real imports commit successful rows independently. Dry runs
        execute the same operations but roll back all database changes.

        Duplicate identifiers are rejected before any row is provisioned.
        """
        if not AcademicPolicy.is_global_admin(actor):
            raise PermissionDenied(
                "Only active global admins can import profiles."
            )

        if kind not in ROW_FORMS:
            raise ValueError(
                f"Unknown import kind: {kind}."
            )

        form_class = ROW_FORMS[kind]

        identity_field = (
            "student_id"
            if kind == "students"
            else "staff_id"
        )

        creator = (
            ProfilesImportService._create_student_row
            if kind == "students"
            else ProfilesImportService._create_staff_row
        )

        duplicate_identifiers = _find_duplicate_identifiers(
            rows,
            identity_field,
        )

        results: list[ImportResult] = []

        # Dry runs retain an outer transaction so every successful
        # simulated operation can be rolled back at the end.
        execution_context = (
            transaction.atomic()
            if dry_run
            else nullcontext()
        )

        with execution_context:

            for row in rows:
                identifier = _get_row_identifier(
                    row,
                    identity_field,
                )

                # Reject all occurrences, not merely the later rows.
                if identifier in duplicate_identifiers:
                    message = (
                        f"{identity_field}: This identifier appears "
                        "multiple times in the import file."
                    )

                    if row.error:
                        message = f"{message} {row.error}"

                    results.append(
                        ImportResult(
                            row=row.number,
                            status="failed",
                            identifier=identifier,
                            message=message,
                        )
                    )

                    continue

                if row.error:
                    results.append(
                        ImportResult(
                            row=row.number,
                            status="failed",
                            identifier=identifier,
                            message=row.error,
                        )
                    )

                    continue

                raw_identifier = row.values.get(
                    identity_field,
                )

                if (
                    raw_identifier is not None
                    and not isinstance(raw_identifier, str)
                ):
                    results.append(
                        ImportResult(
                            row=row.number,
                            status="failed",
                            message=(
                                f"{identity_field}: Institutional "
                                "identifiers must be supplied as text. "
                                "Verify the original identifier before "
                                "correcting the spreadsheet."
                            ),
                        )
                    )

                    continue

                try:
                    # Account, profile and academic records must
                    # either succeed together or roll back together.
                    with transaction.atomic():
                        form = form_class(row.values)

                        if not form.is_valid():
                            raise ValidationError(
                                form.errors.get_json_data(),
                            )

                        outcome = creator(
                            actor,
                            form.cleaned_data,
                        )

                except (
                    DomainError,
                    DjangoValidationError,
                    ValueError,
                ) as exc:
                    message = getattr(
                        exc,
                        "message_dict",
                        None,
                    )

                    if message is None:
                        message = (
                            getattr(exc, "message", None)
                            or str(exc)
                        )

                    results.append(
                        ImportResult(
                            row=row.number,
                            status="failed",
                            identifier=identifier,
                            message=_format_errors(message),
                        )
                    )

                except IntegrityError:
                    results.append(
                        ImportResult(
                            row=row.number,
                            status="failed",
                            identifier=identifier,
                            message=(
                                "A unique or database constraint "
                                "rejected this row."
                            ),
                        )
                    )

                else:
                    status = outcome.status

                    if dry_run:
                        status = {
                            "created": "would_create",
                            "updated": "would_update",
                        }.get(status, status)

                    message = (
                        "Existing matching profile unchanged."
                        if status == "skipped"
                        else ""
                    )

                    results.append(
                        ImportResult(
                            row=row.number,
                            status=status,
                            identifier=identifier,
                            message=message,
                            temporary_password=(
                                ""
                                if dry_run
                                else outcome.temporary_password
                            ),
                        )
                    )

            if dry_run:
                transaction.set_rollback(True)

        return results
    

    @staticmethod
    @sensitive_variables()
    @transaction.atomic
    def _create_student_row(
        actor: User,
        data: dict,
        *,
        reviewed_account: User | None = None,
        strict_create: bool = False,
    ) -> _RowOutcome:
        """Provision a student and optional academic records atomically."""

        identifier = data["student_id"]

        # Lock before resolving an existing account or profile.
        # All new and legacy creation paths use this same lock.
        lock_institutional_identifier(identifier)

        if strict_create:
            user, temporary_password = None, ""
            if reviewed_account is not None:
                user, temporary_password = _reconcile_claim_account(reviewed_account, data)
        else:
            user, temporary_password = _resolve_student_user(data)

        if user is not None:

            existing = Student.objects.filter(
                user=user,
            ).first()

            if existing is not None:

                if existing.student_id != identifier:
                    raise ValidationError({
                        "student_id": [
                            "Account belongs to a different student profile."
                        ],
                    })

                return _RowOutcome(
                    "updated" if temporary_password else "skipped",
                    temporary_password,
                )

        profile_data = {
            "actor": actor,
            "student_id": identifier,
            "first_name": data["first_name"],
            "middle_name": data["middle_name"],
            "last_name": data["last_name"],
            "gender": data["gender_id"],
            "nationality": data["nationality"],
            "bio": data["bio"],
            "admission_status": (
                data["admission_status"]
                or Student.AdmissionStatus.PENDING
            ),
            "eligibility_status": (
                data["eligibility_status"]
                or Student.EligibilityStatus.PENDING
            ),
        }

        if user is None:

            result = IdentityProvisioningService.provision_student(
                **profile_data,
                email=data["account_email"] or None,
                date_of_birth=data["date_of_birth"],
            )

            student = result.profile
            temporary_password = result.temporary_password

        else:
            # Preserve the supported legacy orphan-account workflow.
            student = StudentService.create_student(
                **profile_data,
                user=user,
            )

        if data["program_code"]:

            EnrollmentService.create_enrollment(
                actor=actor,
                student=student,
                program=data["program_code"],
                academic_year=data["academic_year"],
                start_date=data["enrollment_start_date"],
                year_of_study=data["year_of_study"],
                expected_graduation_date=(
                    data["expected_graduation_date"]
                ),
                require_active_year=True,
            )

        if data["campus_id"]:

            CampusAssignmentService.assign_student(
                actor=actor,
                student=student,
                building=data.get("building_id"),
                reason="Explicit building mapping in student import" if data.get("building_id") else "",
                campus=data["campus_id"],
                academic_year=data["academic_year"],
                start_date=data["campus_start_date"],
                campus_arrival_date=data["campus_arrival_date"],
                expected_campus_timezone=data.get(
                    "expected_campus_timezone",
                ),
            )
        
        return _RowOutcome(
            "created",
            temporary_password,
        )

    @staticmethod
    @sensitive_variables()
    @transaction.atomic
    def _create_staff_row(
        actor: User,
        data: dict,
        *,
        reviewed_account: User | None = None,
        strict_create: bool = False,
    ) -> _RowOutcome:
        """Provision a staff identity and its building responsibility."""

        identifier = data["staff_id"]

        lock_institutional_identifier(identifier)

        if strict_create:
            user, temporary_password = None, ""
            if reviewed_account is not None:
                user, temporary_password = _reconcile_claim_account(reviewed_account, data)
        else:
            user, temporary_password = _resolve_staff_user(data)

        if user is not None:

            existing = Staff.objects.filter(
                user=user,
            ).first()

            if existing is not None:

                if existing.staff_id != identifier:
                    raise ValidationError({
                        "staff_id": [
                            "Account belongs to a different staff profile."
                        ],
                    })

                return _RowOutcome(
                    "updated" if temporary_password else "skipped",
                    temporary_password,
                )

        profile_data = {
            "actor": actor,
            "staff_id": identifier,
            "first_name": data["first_name"],
            "middle_name": data["middle_name"],
            "last_name": data["last_name"],
            "gender": data["gender_id"],
            "building": data["building_id"],
            "role": (
                data["role"]
                or Staff.Role.BUILDING_STAFF
            ),
        }

        if user is None:

            result = IdentityProvisioningService.provision_staff(
                **profile_data,
                email=data["account_email"] or None,
                date_of_birth=data["date_of_birth"],
            )

            temporary_password = result.temporary_password

        else:

            StaffService.create_staff(
                **profile_data,
                user=user,
            )

        return _RowOutcome(
            "created",
            temporary_password,
        )

def _resolve_student_user(
    data: dict,
) -> tuple[User | None, str]:
    """Resolve an existing student identity without creating an account."""

    identifier = data["student_id"]

    if Staff.objects.filter(staff_id=identifier).exists():
        raise ValidationError({
            "student_id": [
                "This ID is already used by a staff member."
            ],
        })

    profile = (
        Student.objects.select_related("user")
        .filter(student_id=identifier)
        .first()
    )

    user = (
        profile.user
        if profile is not None
        else _find_unlinked_account_by_email(
            data,
            User.AccountType.STUDENT,
        )
    )

    if user is None:
        # New accounts are created by IdentityProvisioningService.
        return None, ""

    if user.account_type != User.AccountType.STUDENT:
        raise ValidationError({
            "student_id": [
                "Account type does not match the profile."
            ],
        })

    return _reconcile_claim_account(user, data)


def _resolve_staff_user(
    data: dict,
) -> tuple[User | None, str]:
    """Resolve an existing staff identity without creating an account."""

    identifier = data["staff_id"]

    if Student.objects.filter(student_id=identifier).exists():
        raise ValidationError({
            "staff_id": [
                "This ID is already used by a student."
            ],
        })

    profile = (
        Staff.objects.select_related("user")
        .filter(staff_id=identifier)
        .first()
    )

    user = (
        profile.user
        if profile is not None
        else _find_unlinked_account_by_email(
            data,
            User.AccountType.STAFF,
        )
    )

    if user is None:
        return None, ""

    if user.account_type != User.AccountType.STAFF:
        raise ValidationError({
            "staff_id": [
                "Account type does not match the profile."
            ],
        })

    return _reconcile_claim_account(user, data)

def _find_unlinked_account_by_email(data: dict, role: str) -> User | None:
    """Only reuse an orphan account when its unique email identifies it."""
    email = data["account_email"]
    if not email:
        return None
    user = User.objects.select_for_update().filter(email__iexact=email).first()
    if user is None:
        return None
    if user.account_type != role:
        raise ValidationError({"account_email": ["Email belongs to another account type."]})
    if Student.objects.filter(user=user).exists() or Staff.objects.filter(user=user).exists():
        raise ValidationError({"account_email": ["Email belongs to another profile."]})
    return user


@sensitive_variables()
def _reconcile_claim_account(
    user: User,
    data: dict,
) -> tuple[User, str]:
    """
    Validate an existing institutional account and repair an eligible
    legacy account that has never been claimed or used.

    Importing a roster must not reset an established user's password,
    bypass account restrictions or repair privileged identities.
    """
    user = User.objects.select_for_update().get(
        pk=user.pk,
    )

    if (
        user.account_type not in {
            User.AccountType.STUDENT,
            User.AccountType.STAFF,
        }
        or user.is_staff
        or user.is_superuser
    ):
        raise ValidationError({
            "account": [
                "The existing account has an invalid "
                "institutional identity configuration.",
            ],
        })

    if user.date_of_birth != data["date_of_birth"]:
        raise ValidationError({
            "date_of_birth": [
                "Date of birth differs from the existing account.",
            ],
        })

    supplied_email = data["account_email"]

    if (
        supplied_email
        and (user.email or "").casefold()
        != supplied_email.casefold()
    ):
        raise ValidationError({
            "account_email": [
                "Email differs from the existing account.",
            ],
        })

    if (
        not user.is_active
        or user.accountStatus != User.AccountStatus.ACTIVE
    ):
        raise ValidationError({
            "account": [
                "Existing account is not active. "
                "Manage its status separately.",
            ],
        })

    # A normal reimport must never invalidate a previously issued
    # usable credential or reset a claimed user's password.
    if user.is_claimed or user.has_usable_password():
        return user, ""

    # An unclaimed account with previous sign-in activity requires
    # investigation rather than automatic credential replacement.
    if user.last_login is not None:
        raise ValidationError({
            "account": [
                "This account has previous sign-in activity. "
                "Review its credential state separately.",
            ],
        })

    password = generate_temporary_password()

    user.set_password(password)

    user.save(
        update_fields=("password",),
    )

    return user, password


def _format_errors(message: object) -> str:
    """Turn Django and domain field errors into readable row feedback."""
    if not isinstance(message, dict):
        return str(message)
    fragments = []
    for field, details in message.items():
        if isinstance(details, str):
            items = [details]
        elif isinstance(details, (list, tuple)):
            items = [item.get("message", str(item)) if isinstance(item, dict) else str(item) for item in details]
        else:
            items = [str(details)]
        fragments.append(f"{field}: {', '.join(items)}")
    return "; ".join(fragments)
