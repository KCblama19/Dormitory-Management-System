"""Transactional onboarding of student and staff rosters."""

from contextlib import nullcontext
from dataclasses import dataclass, field
from typing import Literal

from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import IntegrityError, transaction
from apps.accounts.utils.credentials import generate_temporary_password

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
    """Carry an internal import result and any newly issued credential."""

    status: ResultStatus

    temporary_password: str = field(
        default="",
        repr=False,
    )

@dataclass(frozen=True)
class _RowOutcome:
    status: ResultStatus
    temporary_password: str = ""


class ProfilesImportService:
    """Use existing Account, Student, Staff, and academic services per row."""

    @staticmethod
    def run(
        *, actor: User, kind: ImportKind, rows: list[ImportRow], dry_run: bool = False
    ) -> list[ImportResult]:
        """Commit each good row independently; roll back all writes in dry-run."""
        if not AcademicPolicy.is_global_admin(actor):
            raise PermissionDenied("Only active global admins can import profiles.")
        if kind not in ROW_FORMS:
            raise ValueError(f"Unknown import kind: {kind}.")

        form_class = ROW_FORMS[kind]
        identity_field = "student_id" if kind == "students" else "staff_id"
        creator = (
            ProfilesImportService._create_student_row
            if kind == "students" else ProfilesImportService._create_staff_row
        )
        results = []
        with transaction.atomic() if dry_run else nullcontext():
            for row in rows:
                identifier = str(row.values.get(identity_field, "")).strip()
                if row.error:
                    results.append(ImportResult(row.number, "failed", identifier, row.error))
                    continue
                try:
                    with transaction.atomic():
                        form = form_class(row.values)
                        if not form.is_valid():
                            raise ValidationError(form.errors.get_json_data())
                        outcome = creator(actor, form.cleaned_data)
                except (DomainError, DjangoValidationError, ValueError) as exc:
                    message = getattr(exc, "message_dict", None)
                    if message is None:
                        message = getattr(exc, "message", None) or str(exc)
                    results.append(ImportResult(row.number, "failed", identifier, _format_errors(message)))
                except IntegrityError:
                    results.append(
                        ImportResult(row.number, "failed", identifier, "A unique or database constraint rejected this row.")
                    )
                else:
                    status = outcome.status
                    if dry_run:
                        status = {"created": "would_create", "updated": "would_update"}.get(status, status)
                    message = "Existing matching profile unchanged." if status == "skipped" else ""
                    results.append(
                        ImportResult(
                            row.number, status, identifier, message,
                            "" if dry_run else outcome.temporary_password,
                        )
                    )
            if dry_run:
                transaction.set_rollback(True)
        return results

    @staticmethod
    def _create_student_row(actor: User, data: dict) -> _RowOutcome:
        """Create account, profile, enrollment, and campus assignment as one unit."""
        user, temporary_password, _ = _resolve_student_user(data)
        existing = Student.objects.filter(user=user).first()
        if existing is not None:
            if existing.student_id != data["student_id"]:
                raise ValidationError({"student_id": ["Account belongs to a different student profile."]})
            return _RowOutcome("updated" if temporary_password else "skipped", temporary_password)

        student = StudentService.create_student(
            actor=actor, user=user, student_id=data["student_id"],
            first_name=data["first_name"], middle_name=data["middle_name"],
            last_name=data["last_name"], gender=data["gender_id"],
            nationality=data["nationality"], bio=data["bio"],
            admission_status=data["admission_status"] or Student.AdmissionStatus.PENDING,
            eligibility_status=data["eligibility_status"] or Student.EligibilityStatus.PENDING,
        )
        if data["program_code"]:
            EnrollmentService.create_enrollment(
                actor=actor, student=student, program=data["program_code"],
                academic_year=data["academic_year"], start_date=data["enrollment_start_date"],
                year_of_study=data["year_of_study"],
                expected_graduation_date=data["expected_graduation_date"],
            )
        if data["campus_id"]:
            CampusAssignmentService.assign_student(
                actor=actor, student=student, campus=data["campus_id"],
                academic_year=data["academic_year"], start_date=data["campus_start_date"],
                campus_arrival_date=data["campus_arrival_date"],
            )
        return _RowOutcome("created", temporary_password)

    @staticmethod
    def _create_staff_row(actor: User, data: dict) -> _RowOutcome:
        """Create a claimable staff account and its building profile together."""
        user, temporary_password, _ = _resolve_staff_user(data)
        existing = Staff.objects.filter(user=user).first()
        if existing is not None:
            if existing.staff_id != data["staff_id"]:
                raise ValidationError({"staff_id": ["Account belongs to a different staff profile."]})
            return _RowOutcome("updated" if temporary_password else "skipped", temporary_password)

        StaffService.create_staff(
            actor=actor, user=user, staff_id=data["staff_id"],
            first_name=data["first_name"], middle_name=data["middle_name"],
            last_name=data["last_name"], gender=data["gender_id"],
            building=data["building_id"], role=data["role"] or Staff.Role.BUILDING_STAFF,
        )
        return _RowOutcome("created", temporary_password)


def _resolve_student_user(data: dict) -> tuple[User, str, bool]:
    """Find the account through Student, or a matching unlinked email."""
    identifier = data["student_id"]
    if Staff.objects.filter(staff_id=identifier).exists():
        raise ValidationError({"student_id": ["This ID is already used by a staff member."]})

    profile = Student.objects.select_related("user").filter(student_id=identifier).first()
    user = profile.user if profile else _find_unlinked_account_by_email(data, User.AccountType.STUDENT)
    if user is None:
        password = generate_temporary_password()
        user = User.objects.create_student(
            email=data["account_email"] or None,
            date_of_birth=data["date_of_birth"], password=password,
        )
        return user, password, True
    if user.account_type != User.AccountType.STUDENT:
        raise ValidationError({"student_id": ["Account type does not match the profile."]})
    return (*_reconcile_claim_account(user, data), False)


def _resolve_staff_user(data: dict) -> tuple[User, str, bool]:
    """Find the account through Staff, or a matching unlinked email."""
    identifier = data["staff_id"]
    if Student.objects.filter(student_id=identifier).exists():
        raise ValidationError({"staff_id": ["This ID is already used by a student."]})

    profile = Staff.objects.select_related("user").filter(staff_id=identifier).first()
    user = profile.user if profile else _find_unlinked_account_by_email(data, User.AccountType.STAFF)
    if user is None:
        password = generate_temporary_password()
        user = User.objects.create_staff(
            email=data["account_email"] or None,
            date_of_birth=data["date_of_birth"], password=password,
        )
        return user, password, True
    if user.account_type != User.AccountType.STAFF:
        raise ValidationError({"staff_id": ["Account type does not match the profile."]})
    return (*_reconcile_claim_account(user, data), False)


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


def _reconcile_claim_account(user: User, data: dict) -> tuple[User, str]:
    """Check identity and repair an unclaimable, never-claimed legacy account.

    Never reset a claimed user's password and never alter a locked account.
    A new credential is issued only when the existing password is unusable.
    """
    user = User.objects.select_for_update().get(pk=user.pk)
    if user.date_of_birth != data["date_of_birth"]:
        raise ValidationError({"date_of_birth": ["Date of birth differs from the existing account."]})
    if data["account_email"] and (user.email or "").casefold() != data["account_email"].casefold():
        raise ValidationError({"account_email": ["Email differs from the existing account."]})
    if not user.is_active or user.accountStatus != User.AccountStatus.ACTIVE:
        raise ValidationError({"account": ["Existing account is not active; manage its status separately."]})
    if user.is_claimed or user.has_usable_password():
        return user, ""

    password = generate_temporary_password()
    user.set_password(password)
    user.save(update_fields=("password",))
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
