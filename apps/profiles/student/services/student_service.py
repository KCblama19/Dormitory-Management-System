from typing import Any
from django.db import IntegrityError, transaction
from django.core.exceptions import ValidationError as DjangoValidationError
from django.contrib.admin.models import LogEntry
from django.db.models import Q
from django.db.models.deletion import ProtectedError, RestrictedError
from apps.core.audit.services import record
from apps.core.db.identity_locks import lock_institutional_identifier

# MODELS
from apps.accounts.models import User
from apps.core.models.gender_model import Gender
from apps.profiles.student.models.student_models import Student

# Database & locking
from apps.core.db.locking import get_locked_instance
from apps.core.policies.actor import current_actor
from apps.core.db.identity_references import get_identity_references

# POLICIES
from apps.core.policies import StudentPolicy

# Application Exceptions
from apps.core.exceptions import (
    ValidationError,
    ConflictError,
    NotFoundError,
    PermissionDenied,
)


class StudentService:
    """
    Service layer to handle business logic and mutations
    for user with Student profile.
    """
    
    ADMISSION_ALLOWED_SOURCES = {
        "accept": frozenset({
            Student.AdmissionStatus.PENDING,
        }),
        "reject": frozenset({
            Student.AdmissionStatus.PENDING,
        }),
        "withdraw": frozenset({
            Student.AdmissionStatus.PENDING,
            Student.AdmissionStatus.ACCEPTED,
        }),
    }

    ACCOUNT_TRANSITIONS = {
        "activate-account": (
            frozenset({User.AccountStatus.LOCKED}),
            User.AccountStatus.ACTIVE,
        ),
        "deactivate-account": (
            frozenset({User.AccountStatus.ACTIVE}),
            User.AccountStatus.LOCKED,
        ),
        "suspend-account": (
            frozenset({
                User.AccountStatus.ACTIVE,
                User.AccountStatus.LOCKED,
            }),
            User.AccountStatus.SUSPENDED,
        ),
        "restore-account": (
            frozenset({User.AccountStatus.SUSPENDED}),
            User.AccountStatus.ACTIVE,
        ),
    }


    _get_identity_references = staticmethod(
        get_identity_references,
    )
    
    @classmethod
    def can_transition_account(
        cls,
        *,
        account: User,
        action: str,
    ) -> bool:
        """Check whether the recorded account state permits an action."""

        if account.account_type != User.AccountType.STUDENT:
            return False

        transition = cls.ACCOUNT_TRANSITIONS.get(action)

        if transition is None:
            return False

        # Permit administrators to repair legacy accounts whose
        # administrative status and authentication flag disagree.
        if (
            action == "activate-account"
            and account.accountStatus == User.AccountStatus.ACTIVE
            and not account.is_active
        ):
            return True

        allowed_sources, _ = transition

        return account.accountStatus in allowed_sources
    
    @classmethod
    def can_transition_admission(
        cls,
        *,
        student: Student,
        action: str,
    ) -> bool:
        """
        Determine whether the recorded admission state allows an action.

        This checks lifecycle state only. Actor authorization is
        enforced separately by StudentPolicy.
        """

        allowed_sources = cls.ADMISSION_ALLOWED_SOURCES.get(
            action,
            frozenset(),
        )

        return student.admission_status in allowed_sources

    @staticmethod
    def _get_locked_student(student: Student) -> Student:
        """Reload the profile under the same row lock used by allocation."""
        try:
            return get_locked_instance(Student, student.pk, mode="exclusive")
        except Student.DoesNotExist as exc:
            raise NotFoundError("The requested student could not be found.") from exc

    @staticmethod
    def _is_housing_eligible(student: Student) -> bool:
        """Check the admission and housing statuses required for accommodation."""
        return (
            student.admission_status == Student.AdmissionStatus.ACCEPTED
            and student.eligibility_status == Student.EligibilityStatus.ELIGIBLE
        )

    @staticmethod
    def _save_housing_status(student: Student, *, field: str, value: str) -> Student:
        """Save a status change and flag assignments when eligibility is lost.

        The caller holds the exclusive Student lock inside its transaction.
        The same transaction saves the new profile status and opens the
        assignment review, so both changes roll back if either one fails.
        """
        was_eligible = StudentService._is_housing_eligible(student)

        setattr(student, field, value)
        try:
            student.save(update_fields=[field, "updated_at"])
        except DjangoValidationError as exc:
            raise ValidationError(exc.message_dict) from exc

        # Repeated saves of an ineligible status should not reopen a review
        # that the building manager has already decided.
        if was_eligible and not StudentService._is_housing_eligible(student):
            from apps.assignments.services.assignment_service import AssignmentService

            AssignmentService.flag_eligibility_review(student=student)

        return student

    @staticmethod
    @transaction.atomic
    def create_student(
        *,
        actor: User,
        user: User,
        student_id: str,
        first_name: str,
        middle_name: str = "",
        last_name: str,
        gender: Gender,
        nationality: Any,
        admission_status: str = Student.AdmissionStatus.ACCEPTED,
        eligibility_status: str = Student.EligibilityStatus.PENDING,
        bio: str = "",
    ) -> Student:
        """
        Creates a new student profiles linked to a user
        account.

        Raises:
            PermissionDenied: if actor lacks creation rights
            ConflictError: If student_id already exists or
                           user already has a profile.
            ValidationError: If user account type is invalid
                             or model validation fails

        """

        actor = current_actor(actor, lock=True)
        if not StudentPolicy.can_create_student(actor):
            raise PermissionDenied(
                "You do not have permission to create students."
            )

        try:
            user = User.objects.select_for_update().get(pk=user.pk)
        except User.DoesNotExist as exc:
            raise NotFoundError("The selected student account no longer exists.") from exc

        student_id = str(student_id).strip()
        lock_institutional_identifier(student_id)
        
        # Claim/login identifiers must resolve to exactly one profile across roles.
        from apps.profiles.staff.models.staff_models import Staff
        if Staff.objects.filter(staff_id=student_id).exists():
            raise ConflictError("This institutional ID is already assigned to a staff member.")
        if Student.objects.filter(student_id=student_id).exists():
            raise ConflictError(
                f"Student ID '{student_id}' already exists."
            )

        if Student.objects.filter(user=user).exists():
            raise ConflictError(
                "This user already has a student profile."
            )

        if not user.is_student:
            raise ValidationError(
                "The user account must have STUDENT account type."
            )

        student = Student(
            user=user,
            student_id=student_id,
            first_name=first_name.strip(),
            middle_name=middle_name.strip(),
            last_name=last_name.strip(),
            gender=gender,
            nationality=nationality,
            admission_status=admission_status,
            eligibility_status=eligibility_status,
            bio=bio.strip(),
        )

        try:
            with transaction.atomic():
                student.save()
        except DjangoValidationError as exc:
            raise ValidationError(exc.message_dict) from exc
        except IntegrityError as exc:
            if Student.objects.filter(user=user).exists():
                raise ConflictError("This user already has a student profile.") from exc
            if Student.objects.filter(student_id=student_id).exists():
                raise ConflictError(f"Student ID '{student_id}' already exists.") from exc
            raise

        record("student.provisioned", student, actor=actor)
        return student


    @staticmethod
    @transaction.atomic
    def update_profile(
        *,
        actor: User,
        student: Student,
        first_name: str | None = None,
        middle_name: str | None = None,
        last_name: str | None = None,
        bio: str,
        nationality: str | None = None,
    ) -> Student:
        """
        Update personal information within the actor's permissions.

        Students may edit ordinary personal details on their own
        profiles. Nationality corrections require a global administrator
        because nationality influences accommodation population rules.

        Omitting nationality preserves the existing database value.
        """

        # Reject unauthorized actors before acquiring a database lock.
        if not (
            StudentPolicy.can_update_own_profile(actor, student)
            or StudentPolicy.can_manage_student(actor, student)
        ):
            raise PermissionDenied(
                "You do not have permission to edit this profile."
            )

        student = StudentService._get_locked_student(student)

        actor = current_actor(actor, lock=True)
        # Recheck ownership against the freshly loaded record.
        if not (
            StudentPolicy.can_update_own_profile(actor, student)
            or StudentPolicy.can_manage_student(actor, student)
        ):
            raise PermissionDenied(
                "You do not have permission to edit this profile."
            )

        previous_nationality = student.nationality.code
        population_changed = False

        update_fields = [
            "bio",
            "updated_at",
        ]

        # Omitted name fields preserve the institutional identity.
        # Explicit name changes require administrative permission.
        requested_names = {
            "first_name": first_name,
            "middle_name": middle_name,
            "last_name": last_name,
        }

        for field_name, value in requested_names.items():

            if value is None:
                continue

            normalized_value = value.strip()

            if normalized_value == getattr(student, field_name):
                continue

            if not StudentPolicy.can_change_student_name(actor, student):
                raise PermissionDenied(
                    "Only a global administrator can change "
                    "institutional student names."
                )

            setattr(student, field_name, normalized_value)
            update_fields.append(field_name)

        if nationality is not None:

            requested_nationality = (
                str(nationality).strip().upper()
            )

            if requested_nationality != previous_nationality:

                if not StudentPolicy.can_change_nationality(
                    actor,
                    student,
                ):
                    raise PermissionDenied(
                        "Only a global administrator can change "
                        "student nationality."
                    )

                student.nationality = requested_nationality
                update_fields.append("nationality")

                # The accommodation service distinguishes Chinese
                # students from international students using "CN".
                population_changed = (
                    (previous_nationality == "CN")
                    != (requested_nationality == "CN")
                )

        student.bio = bio.strip()

        try:
            student.save(update_fields=update_fields)

        except DjangoValidationError as exc:
            raise ValidationError(exc.message_dict) from exc

        if population_changed:
            from apps.assignments.services.assignment_service import (
                AssignmentService,
            )

            # A population change may invalidate compatibility with
            # the student's current building. Preserve accommodation
            # records and let authorized staff review the assignment.
            AssignmentService.flag_eligibility_review(
                student=student,
            )

        record("student.profile_updated", student, actor=actor)
        return student


    @staticmethod
    @transaction.atomic
    def accept_student(
        *,
        actor: User,
        student: Student,
    ) -> Student:
        """Accept a student whose admission decision is pending."""

        actor = current_actor(actor, lock=True)
        if not StudentPolicy.can_accept_student(actor, student):
            raise PermissionDenied(
                "You do not have permission to accept this student."
            )

        student = StudentService._get_locked_student(student)

        if not StudentService.can_transition_admission(
            student=student,
            action="accept",
        ):
            raise ConflictError(
                "Only a pending student can be accepted."
            )

        student = StudentService._save_housing_status(
            student,
            field="admission_status",
            value=Student.AdmissionStatus.ACCEPTED,
        )
        record("student.accept_student", student, actor=actor)
        return student

    @staticmethod
    @transaction.atomic
    def reject_student(
        *,
        actor: User,
        student: Student,
    ) -> Student:
        """Reject a student whose admission decision is pending."""

        actor = current_actor(actor, lock=True)
        if not StudentPolicy.can_reject_student(actor, student):
            raise PermissionDenied(
                "You do not have permission to reject this student."
            )

        student = StudentService._get_locked_student(student)

        if not StudentService.can_transition_admission(
            student=student,
            action="reject",
        ):
            raise ConflictError(
                "Only a pending student can be rejected."
            )

        student = StudentService._save_housing_status(
            student,
            field="admission_status",
            value=Student.AdmissionStatus.REJECTED,
        )
        record("student.reject_student", student, actor=actor)
        return student

    @staticmethod
    @transaction.atomic
    def withdraw_student(
        *,
        actor: User,
        student: Student,
    ) -> Student:
        """
        Withdraw a pending or accepted student's admission.

        Preserve all institutional and accommodation records.
        Existing active assignments are flagged for review when
        the withdrawal removes the student's housing eligibility.
        """

        actor = current_actor(actor, lock=True)
        if not StudentPolicy.can_withdraw_student(actor, student):
            raise PermissionDenied(
                "You do not have permission to withdraw this student."
            )

        student = StudentService._get_locked_student(student)

        if not StudentService.can_transition_admission(
            student=student,
            action="withdraw",
        ):
            raise ConflictError(
                "Only pending or accepted students can be withdrawn."
            )

        student = StudentService._save_housing_status(
            student,
            field="admission_status",
            value=Student.AdmissionStatus.WITHDRAWN,
        )
        record("student.withdraw_student", student, actor=actor)
        return student
      
    @staticmethod
    @transaction.atomic
    def set_eligibility(
        *,
        actor: User,
        student: Student,
        eligibility_status: str,
        expected_eligibility_status: str | None = None,
    ) -> Student:
        """
        Change a student's administrative housing eligibility.

        When supplied, expected_eligibility_status represents the
        status observed by the administrator before submission.
        Comparing it against the locked record prevents stale
        decisions from overwriting a more recent status change.

        Losing accommodation eligibility may initiate an assignment
        review, but does not automatically terminate accommodation.
        """

        actor = current_actor(actor, lock=True)
        if not StudentPolicy.can_set_eligibility(actor, student):
            raise PermissionDenied(
                "You do not have permission to change this "
                "student's eligibility."
            )

        if eligibility_status not in Student.EligibilityStatus.values:
            raise ValidationError(
                f"Invalid eligibility status: {eligibility_status}"
            )

        student = StudentService._get_locked_student(student)

        if (
            expected_eligibility_status is not None
            and student.eligibility_status != expected_eligibility_status
        ):
            raise ConflictError(
                "Housing eligibility has changed since you opened "
                "the form. Review the current status and try again."
            )

        if student.eligibility_status == eligibility_status:
            return student

        student = StudentService._save_housing_status(
            student,
            field="eligibility_status",
            value=eligibility_status,
        )
        record("student.set_eligibility", student, actor=actor)
        return student
              

    @staticmethod
    @transaction.atomic
    def activate_account(
        *,
        actor: User,
        student: Student,
        expected_account_status: str | None = None,
    ) -> Student:
        """Unlock a student account without bypassing suspension."""

        actor = current_actor(actor, lock=True)
        if not StudentPolicy.can_activate_student_account(actor, student):
            raise PermissionDenied(
                "You do not have permission to activate this account."
            )

        student = StudentService._set_account_status(
            student,
            action="activate-account",
            expected_account_status=expected_account_status,
        )
        record("user.activate_account", student, actor=actor, new={"account_status": student.user.accountStatus})
        return student

    @staticmethod
    @transaction.atomic
    def deactivate_account(
        *,
        actor: User,
        student: Student,
        expected_account_status: str | None = None,
    ) -> Student:
        """Lock an active student account and restrict authentication."""

        actor = current_actor(actor, lock=True)
        if not StudentPolicy.can_deactivate_student_account(actor, student):
            raise PermissionDenied(
                "You do not have permission to lock this account."
            )

        student = StudentService._set_account_status(
            student,
            action="deactivate-account",
            expected_account_status=expected_account_status,
        )
        record("user.deactivate_account", student, actor=actor, new={"account_status": student.user.accountStatus})
        return student

    @staticmethod
    @transaction.atomic
    def suspend_account(
        *,
        actor: User,
        student: Student,
        expected_account_status: str | None = None,
    ) -> Student:
        """Suspend an active or locked student account."""

        actor = current_actor(actor, lock=True)
        if not StudentPolicy.can_suspend_student_account(actor, student):
            raise PermissionDenied(
                "You do not have permission to suspend this account."
            )

        student = StudentService._set_account_status(
            student,
            action="suspend-account",
            expected_account_status=expected_account_status,
        )
        record("user.suspend_account", student, actor=actor, new={"account_status": student.user.accountStatus})
        return student

    @staticmethod
    @transaction.atomic
    def restore_account(
        *,
        actor: User,
        student: Student,
        expected_account_status: str | None = None,
    ) -> Student:
        """Restore a suspended student account to active status."""

        actor = current_actor(actor, lock=True)
        if not StudentPolicy.can_restore_student_account(actor, student):
            raise PermissionDenied(
                "You do not have permission to restore this account."
            )

        student = StudentService._set_account_status(
            student,
            action="restore-account",
            expected_account_status=expected_account_status,
        )
        record("user.restore_account", student, actor=actor, new={"account_status": student.user.accountStatus})
        return student

    @staticmethod
    def _set_account_status(
        student: Student,
        *,
        action: str,
        expected_account_status: str | None = None,
    ) -> Student:
        """
        Apply an authorized account transition under database locks.

        The caller supplies the transaction and checks actor permission.
        Lock Student before User, then validate the fresh account state.

        Account transitions do not change claim status, credentials,
        academic records, or administrative housing eligibility.
        """

        student = StudentService._get_locked_student(student)

        try:
            user = User.objects.select_for_update().get(
                pk=student.user_id,
            )
        except User.DoesNotExist as exc:
            raise NotFoundError(
                "The associated student account no longer exists."
            ) from exc

        if user.account_type != User.AccountType.STUDENT:
            raise ConflictError(
                "The linked account is not a student account."
            )

        # Protect against decisions made from an outdated profile.
        if (
            expected_account_status is not None
            and user.accountStatus != expected_account_status
        ):
            raise ConflictError(
                "The account status has changed since you opened "
                "the confirmation. Review the current status."
            )

        if not StudentService.can_transition_account(
            account=user,
            action=action,
        ):
            raise ConflictError(
                "This account operation is not available "
                "for the current account status."
            )

        _, target_status = StudentService.ACCOUNT_TRANSITIONS[action]

        user.accountStatus = target_status
        user.is_active = target_status == User.AccountStatus.ACTIVE
        if not user.is_active:
            user.session_version += 1

        try:
            user.save(
                update_fields=[
                    "accountStatus",
                    "is_active",
                    "session_version",
                ],
            )
        except DjangoValidationError as exc:
            raise ValidationError(exc.message_dict) from exc

        student.user = user

        return student


    @staticmethod
    def get_ready_for_accommodation(
        *,
        student_id: str,
    ) -> Student | None:
        """
        Retrieve an accommodation-ready student by institutional ID.

        The institutional student ID is distinct from the internal
        Student primary key and the associated User account UUID.

        Returns None when no student matches the identifier or the
        matching student does not satisfy the basic accommodation
        readiness requirements.

        This lookup does not replace final booking or allocation
        authorization, which must be enforced by the respective
        domain services.
        """

        return (
            Student.objects
            .ready_for_accommodation()
            .filter(student_id=student_id.strip())
            .first()
        )

    @staticmethod
    def get_deletion_blockers(
        *,
        student: Student,
        account: User,
    ) -> list[str]:
        """
        Explain why a provisioned student identity cannot be removed.

        The result is advisory when used for presentation. The deletion
        operation repeats these checks under database locks.
        """

        blockers = []

        if account.pk != student.user_id:
            return [
                "The supplied account does not belong to this student."
            ]

        if account.account_type != User.AccountType.STUDENT:
            blockers.append(
                "The linked account is not a student account."
            )

        if account.is_staff or account.is_superuser:
            blockers.append(
                "The linked account has administrative privileges."
            )

        if (
            account.accountStatus != User.AccountStatus.LOCKED
            or account.is_active
        ):
            blockers.append(
                "Lock the student account before deleting the identity."
            )

        if account.is_claimed:
            blockers.append(
                "An account that has been claimed cannot be deleted."
            )

        if account.last_login is not None:
            blockers.append(
                "An account with previous sign-in activity "
                "cannot be deleted."
            )

        if student.admission_status != Student.AdmissionStatus.PENDING:
            blockers.append(
                "The student has an existing admission decision."
            )

        if student.eligibility_status != Student.EligibilityStatus.PENDING:
            blockers.append(
                "The student has an existing housing eligibility decision."
            )

        # Avoid scanning every dependency table when the basic
        # identity requirements already prohibit permanent deletion.
        if blockers:
            return blockers

        student_references = StudentService._get_identity_references(
            student,
        )

        account_references = StudentService._get_identity_references(
            account,
            exclude_fields=(
                Student._meta.get_field("user"),
            ),
        )

        if student_references:
            blockers.append(
                "The student has related records: "
                + ", ".join(student_references)
                + "."
            )

        if account_references:
            blockers.append(
                "The authentication account has related records: "
                + ", ".join(account_references)
                + "."
            )

        # Django admin's audit log identifies its target through
        # a content type and object ID, not a direct foreign key.
        # Reverse relationship inspection cannot discover this link.
        has_audit_history = LogEntry.objects.filter(
            Q(
                content_type__app_label=Student._meta.app_label,
                content_type__model=Student._meta.model_name,
                object_id=str(student.pk),
            )
            | Q(
                content_type__app_label=User._meta.app_label,
                content_type__model=User._meta.model_name,
                object_id=str(account.pk),
            )
        ).exists()

        if has_audit_history:
            blockers.append(
                "The student identity has administrative audit history."
            )

        return blockers

    @staticmethod
    def delete_student(
        *,
        actor: User,
        student: Student,
        confirmation_student_id: str,
    ) -> None:
        """
        Permanently remove an unused student and its linked account.

        Never remove academic, accommodation, or audit history as
        a side effect of identity deletion.
        """

        if not StudentPolicy.can_delete_student(actor, student):
            raise PermissionDenied(
                "You do not have permission to delete this student."
            )

        try:
            with transaction.atomic():

                # Preserve the existing Student -> User lock order
                # used by student account lifecycle operations.
                student = StudentService._get_locked_student(student)

                try:
                    account = User.objects.select_for_update().get(
                        pk=student.user_id,
                    )
                except User.DoesNotExist as exc:
                    raise NotFoundError(
                        "The associated student account no longer exists."
                    ) from exc

                actor = current_actor(actor, lock=True)
                if not StudentPolicy.can_delete_student(actor, student):
                    raise PermissionDenied(
                        "You do not have permission to delete this student."
                    )

                if confirmation_student_id.strip() != student.student_id:
                    raise ValidationError(
                        "Enter the correct student ID to confirm deletion."
                    )

                blockers = StudentService.get_deletion_blockers(
                    student=student,
                    account=account,
                )

                if blockers:
                    raise ConflictError(" ".join(blockers))

                # The User relationship is protected. Delete the
                # unused Student profile before deleting its account.
                student.delete()
                account.delete()

        except (ProtectedError, RestrictedError) as exc:
            raise ConflictError(
                "This student identity is referenced by other records "
                "and cannot be deleted."
            ) from exc

        except IntegrityError as exc:
            raise ConflictError(
                "The student identity could not be deleted because "
                "its database relationships have changed."
            ) from exc
