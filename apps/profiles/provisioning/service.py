
"""Transactional provisioning of complete institutional identities."""

from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Generic, TypeVar

from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import IntegrityError, transaction

from apps.accounts.models import User
from apps.accounts.utils.credentials import generate_temporary_password
from apps.accommodations.models import Building, Campus
from apps.core.db.identity_locks import lock_institutional_identifier
from apps.core.exceptions import (
    ConflictError,
    PermissionDenied,
    ValidationError,
)
from apps.core.models.gender_model import Gender
from apps.core.policies import StaffPolicy, StudentPolicy
from apps.profiles.staff.models.staff_models import Staff
from apps.profiles.staff.services.staff_service import StaffService
from apps.profiles.student.models.student_models import Student
from apps.profiles.student.services.campus_assignment_service import CampusAssignmentService
from apps.profiles.student.services.student_service import StudentService


ProfileT = TypeVar("ProfileT", Student, Staff)


@dataclass(frozen=True)
class ProvisioningResult(Generic[ProfileT]):
    """
    Return a newly provisioned identity to its authorized caller.

    The temporary password is intentionally excluded from the
    automatic representation. Callers must handle its disclosure
    explicitly and must not serialize the entire result into logs.
    """

    account: User
    profile: ProfileT
    temporary_password: str = field(repr=False)


class IdentityProvisioningService:
    """
    Create institutional authentication and profile records together.

    Existing domain services retain responsibility for profile rules,
    operational authorization and accommodation constraints.
    """

    @classmethod
    def provision_student(
        cls,
        *,
        actor: User,
        student_id: str,
        first_name: str,
        last_name: str,
        gender: Gender,
        nationality: str,
        date_of_birth: date,
        middle_name: str = "",
        email: str | None = None,
        bio: str = "",
        admission_status: str = Student.AdmissionStatus.ACCEPTED,
        eligibility_status: str = Student.EligibilityStatus.PENDING,
        temporary_password: str | None = None,
        campus: Campus | None = None,
        building: Building | None = None,
        placement_start_date: date | None = None,
        placement_reason: str = "",
    ) -> ProvisioningResult[Student]:
        """Create a claimable account and its Student profile."""

        if not StudentPolicy.can_create_student(actor):
            raise PermissionDenied(
                "You do not have permission to provision students."
            )

        if campus is None and (building is not None or placement_start_date is not None or placement_reason):
            raise ValidationError({"campus": ["Select the campus for this placement."]})
        if campus is not None and placement_start_date is None:
            raise ValidationError({"placement_start_date": ["Enter the placement start date."]})

        try:
            with transaction.atomic():

                identifier = cls._normalize_identifier(
                    student_id,
                    field_name="student_id",
                )

                account, password = cls._create_account(
                    account_type=User.AccountType.STUDENT,
                    identifier=identifier,
                    first_name=first_name,
                    last_name=last_name,
                    gender=gender,
                    date_of_birth=date_of_birth,
                    email=email,
                    temporary_password=temporary_password,
                )

                student = StudentService.create_student(
                    actor=actor,
                    user=account,
                    student_id=identifier,
                    first_name=first_name,
                    middle_name=middle_name,
                    last_name=last_name,
                    gender=gender,
                    nationality=nationality,
                    bio=bio,
                    admission_status=admission_status,
                    eligibility_status=eligibility_status,
                )

                if campus is not None:
                    CampusAssignmentService.assign_student(
                        actor=actor,
                        student=student,
                        campus=campus,
                        building=building,
                        start_date=placement_start_date,
                        reason=placement_reason,
                    )

                return ProvisioningResult(
                    account=account,
                    profile=student,
                    temporary_password=password,
                )

        except IntegrityError as exc:
            raise ConflictError(
                "Student provisioning failed because another "
                "record conflicts with the supplied identity."
            ) from exc

    @classmethod
    def provision_staff(
        cls,
        *,
        actor: User,
        staff_id: str,
        first_name: str,
        last_name: str,
        gender: Gender,
        building: Building,
        date_of_birth: date,
        middle_name: str = "",
        email: str | None = None,
        role: str = Staff.Role.BUILDING_STAFF,
        temporary_password: str | None = None,
    ) -> ProvisioningResult[Staff]:
        """Create a claimable account and its Staff profile."""

        if role not in Staff.Role.values:
            raise ValidationError({
                "role": ["Select a valid staff role."],
            })

        if not StaffPolicy.can_create_staff_with_role(
            actor,
            building,
            role,
        ):
            raise PermissionDenied(
                "You do not have permission to provision staff "
                "with this role in the selected building."
            )

        try:
            with transaction.atomic():

                identifier = cls._normalize_identifier(
                    staff_id,
                    field_name="staff_id",
                )

                account, password = cls._create_account(
                    account_type=User.AccountType.STAFF,
                    identifier=identifier,
                    first_name=first_name,
                    last_name=last_name,
                    gender=gender,
                    date_of_birth=date_of_birth,
                    email=email,
                    temporary_password=temporary_password,
                )

                # StaffService rechecks delegated management authority
                # and building responsibility under database locks.
                staff = StaffService.create_staff(
                    actor=actor,
                    user=account,
                    staff_id=identifier,
                    first_name=first_name,
                    middle_name=middle_name,
                    last_name=last_name,
                    gender=gender,
                    building=building,
                    role=role,
                )

                return ProvisioningResult(
                    account=account,
                    profile=staff,
                    temporary_password=password,
                )

        except IntegrityError as exc:
            raise ConflictError(
                "Staff provisioning failed because another "
                "record conflicts with the supplied identity."
            ) from exc

    @staticmethod
    def _normalize_identifier(
        identifier: str,
        *,
        field_name: str,
    ) -> str:
        """Preserve institutional identifiers as strings."""

        if not isinstance(identifier, str):
            raise ValidationError({
                field_name: [
                    "Enter a valid institutional identifier."
                ],
            })

        identifier = identifier.strip()

        if not identifier or len(identifier) > 10:
            raise ValidationError({
                field_name: [
                    "The identifier must contain 1–10 characters."
                ],
            })

        return identifier

    @staticmethod
    def _validate_reference_data(
        *,
        gender: Gender,
        date_of_birth: date,
    ) -> None:
        """Validate information required to establish a new identity."""

        if (
            not isinstance(date_of_birth, date)
            or isinstance(date_of_birth, datetime)
            or date_of_birth > date.today()
        ):
            raise ValidationError({
                "date_of_birth": [
                    "Enter a valid date of birth that is not in the future."
                ],
            })

        if not Gender.objects.filter(
            pk=getattr(gender, "pk", None),
            is_active=True,
        ).exists():
            raise ValidationError({
                "gender": [
                    "Select an active gender record."
                ],
            })

    @classmethod
    def _create_account(
        cls,
        *,
        account_type: str,
        identifier: str,
        first_name: str,
        last_name: str,
        gender: Gender,
        date_of_birth: date,
        email: str | None,
        temporary_password: str | None,
    ) -> tuple[User, str]:
        """
        Validate uniqueness and create a claimable User account.

        The surrounding provisioning transaction owns the
        identifier lock and all subsequent database writes.
        """

        cls._validate_reference_data(
            gender=gender,
            date_of_birth=date_of_birth,
        )

        lock_institutional_identifier(identifier)

        if (
            Student.objects.filter(student_id=identifier).exists()
            or Staff.objects.filter(staff_id=identifier).exists()
        ):
            raise ConflictError(
                f"Institutional ID '{identifier}' is already registered."
            )

        email = email.strip() if email else None
        email = email or None

        if email and User.objects.filter(
            email__iexact=email,
        ).exists():
            raise ValidationError({
                "email": [
                    "This email address is already registered."
                ],
            })

        password = (
            generate_temporary_password()
            if temporary_password is None
            else temporary_password
        )

        if not isinstance(password, str) or not password:
            raise ValidationError({
                "temporary_password": [
                    "A temporary password is required."
                ],
            })

        # Supply identity information to Django's password validators
        # without duplicating institutional names on the saved User.
        candidate = User(
            account_type=account_type,
            email=email,
            first_name=first_name.strip(),
            last_name=last_name.strip(),
            date_of_birth=date_of_birth,
        )

        try:
            validate_password(password, user=candidate)

        except DjangoValidationError as exc:
            raise ValidationError({
                "temporary_password": exc.messages,
            }) from exc

        creators = {
            User.AccountType.STUDENT: User.objects.create_student,
            User.AccountType.STAFF: User.objects.create_staff,
        }

        try:
            account = creators[account_type](
                email=email,
                date_of_birth=date_of_birth,
                password=password,
            )

        except DjangoValidationError as exc:
            errors = (
                exc.message_dict
                if hasattr(exc, "error_dict")
                else exc.messages
            )

            raise ValidationError(errors) from exc

        return account, password
