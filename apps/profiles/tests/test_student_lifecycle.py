
"""Regression tests for student profile lifecycle operations."""

from datetime import date
from unittest.mock import patch

from django.test import TestCase
from django.contrib.auth import SESSION_KEY
from django.urls import reverse

from apps.accounts.models import User
from apps.assignments.services.assignment_service import AssignmentService
from apps.core.exceptions import (
    ConflictError,
    PermissionDenied,
    ValidationError,
)
from apps.core.models.gender_model import Gender
from apps.profiles.student.models.student_models import Student
from apps.profiles.student.services.student_service import StudentService
from apps.accounts.backends.profile_identifier_backend import (
    ProfileIdentifierBackend,
)


class StudentLifecycleTests(TestCase):
    """Verify authorization, state changes and transactional integrity."""

    @classmethod
    def setUpTestData(cls):

        cls.admin = User.objects.create_superuser(
            email="lifecycle-admin@example.com",
            password="LifecycleTestPassword123!",
        )

        cls.staff = User.objects.create_staff(
            date_of_birth=date(1990, 1, 1),
        )

        cls.gender, _ = Gender.objects.get_or_create(
            code="M",
            defaults={"name": "Male"},
        )

        cls.user = User.objects.create_student(
            date_of_birth=date(2003, 4, 8),
        )

        cls.student = StudentService.create_student(
            actor=cls.admin,
            user=cls.user,
            student_id="STU001",
            first_name="Amara",
            last_name="Mensah",
            gender=cls.gender,
            nationality="LR",
            admission_status=Student.AdmissionStatus.ACCEPTED,
            eligibility_status=Student.EligibilityStatus.ELIGIBLE,
        )

    def setUp(self) -> None:
        """Prepare the student profile URL for each integration test."""

        self.detail_url = reverse(
            "profiles:student-detail",
            kwargs={"pk": self.student.pk},
        )

    def admission_operation_url(self, action: str) -> str:
        """Resolve the endpoint for an admission operation."""

        return reverse(
            f"profiles:student-{action}",
            kwargs={"pk": self.student.pk},
        )
        
    # ---------------------------------------------------------
    # ADMISSION WITHDRAWAL
    # ---------------------------------------------------------

    def test_admin_can_withdraw_accepted_student(self):
        """Withdrawal must invoke the authorization policy correctly."""

        with patch.object(
            AssignmentService,
            "flag_eligibility_review",
        ) as review:

            result = StudentService.withdraw_student(
                actor=self.admin,
                student=self.student,
            )

        self.student.refresh_from_db()

        self.assertEqual(
            self.student.admission_status,
            Student.AdmissionStatus.WITHDRAWN,
        )

        self.assertEqual(
            self.student.eligibility_status,
            Student.EligibilityStatus.ELIGIBLE,
        )

        # Admission and eligibility remain independent fields.
        # Nevertheless, losing accepted admission requires review.
        review.assert_called_once_with(student=result)

    def test_pending_student_withdrawal_does_not_open_eligibility_review(self):

        self.student.admission_status = (
            Student.AdmissionStatus.PENDING
        )

        self.student.save(
            update_fields=["admission_status", "updated_at"],
        )

        with patch.object(
            AssignmentService,
            "flag_eligibility_review",
        ) as review:

            StudentService.withdraw_student(
                actor=self.admin,
                student=self.student,
            )

        self.student.refresh_from_db()

        self.assertEqual(
            self.student.admission_status,
            Student.AdmissionStatus.WITHDRAWN,
        )

        review.assert_not_called()

    def test_rejected_student_cannot_be_withdrawn(self):

        self.student.admission_status = (
            Student.AdmissionStatus.REJECTED
        )

        self.student.save(
            update_fields=["admission_status", "updated_at"],
        )

        with self.assertRaises(ConflictError):

            StudentService.withdraw_student(
                actor=self.admin,
                student=self.student,
            )

        self.student.refresh_from_db()

        self.assertEqual(
            self.student.admission_status,
            Student.AdmissionStatus.REJECTED,
        )

    # ---------------------------------------------------------
    # AUTHORIZATION
    # ---------------------------------------------------------

    def test_unauthorized_lifecycle_operations_do_not_lock_student(self):
        """Administrative permission must be checked before locking."""

        operations = (
            ("accept", StudentService.accept_student, {}),
            ("reject", StudentService.reject_student, {}),
            ("withdraw", StudentService.withdraw_student, {}),
            (
                "eligibility",
                StudentService.set_eligibility,
                {
                    "eligibility_status": (
                        Student.EligibilityStatus.INELIGIBLE
                    ),
                },
            ),
            ("activate", StudentService.activate_account, {}),
            ("lock", StudentService.deactivate_account, {}),
            ("suspend", StudentService.suspend_account, {}),
            ("restore", StudentService.restore_account, {}),
        )

        for actor in (self.user, self.staff):

            for name, operation, extra in operations:

                with self.subTest(
                    actor=actor.account_type,
                    operation=name,
                ):

                    with patch.object(
                        StudentService,
                        "_get_locked_student",
                    ) as lock:

                        with self.assertRaises(PermissionDenied):

                            operation(
                                actor=actor,
                                student=self.student,
                                **extra,
                            )

                        lock.assert_not_called()

        self.student.refresh_from_db()
        self.user.refresh_from_db()

        self.assertEqual(
            self.student.admission_status,
            Student.AdmissionStatus.ACCEPTED,
        )

        self.assertEqual(
            self.student.eligibility_status,
            Student.EligibilityStatus.ELIGIBLE,
        )

        self.assertEqual(
            self.user.accountStatus,
            User.AccountStatus.ACTIVE,
        )

    # ---------------------------------------------------------
    # HOUSING ELIGIBILITY
    # ---------------------------------------------------------

    def test_invalid_eligibility_status_is_rejected_before_locking(self):

        with patch.object(
            StudentService,
            "_get_locked_student",
        ) as lock:

            with self.assertRaises(ValidationError):

                StudentService.set_eligibility(
                    actor=self.admin,
                    student=self.student,
                    eligibility_status="INVALID",
                )

            lock.assert_not_called()

    def test_losing_housing_eligibility_flags_assignment_review(self):

        with patch.object(
            AssignmentService,
            "flag_eligibility_review",
        ) as review:

            result = StudentService.set_eligibility(
                actor=self.admin,
                student=self.student,
                eligibility_status=(
                    Student.EligibilityStatus.SUSPENDED
                ),
            )

        self.student.refresh_from_db()

        self.assertEqual(
            self.student.eligibility_status,
            Student.EligibilityStatus.SUSPENDED,
        )

        self.assertEqual(
            self.student.admission_status,
            Student.AdmissionStatus.ACCEPTED,
        )

        review.assert_called_once_with(student=result)

    def test_repeated_ineligible_status_does_not_reopen_review(self):

        with patch.object(
            AssignmentService,
            "flag_eligibility_review",
        ) as review:

            for _ in range(2):

                StudentService.set_eligibility(
                    actor=self.admin,
                    student=self.student,
                    eligibility_status=(
                        Student.EligibilityStatus.INELIGIBLE
                    ),
                )

        # Only the original transition out of eligible standing
        # should initiate an assignment review.
        review.assert_called_once()

    def test_eligibility_change_rolls_back_if_assignment_review_fails(self):

        with patch.object(
            AssignmentService,
            "flag_eligibility_review",
            side_effect=ConflictError(
                "Assignment review could not be opened."
            ),
        ):

            with self.assertRaises(ConflictError):

                StudentService.set_eligibility(
                    actor=self.admin,
                    student=self.student,
                    eligibility_status=(
                        Student.EligibilityStatus.INELIGIBLE
                    ),
                )

        self.student.refresh_from_db()

        self.assertEqual(
            self.student.eligibility_status,
            Student.EligibilityStatus.ELIGIBLE,
        )

    # ---------------------------------------------------------
    # ACCOUNT LIFECYCLE
    # ---------------------------------------------------------

    def test_account_lock_preserves_identity_and_credentials(self):

        self.user.set_password("StudentTestPassword123!")
        self.user.is_claimed = True

        self.user.save(
            update_fields=["password", "is_claimed"],
        )

        original_password = self.user.password

        StudentService.deactivate_account(
            actor=self.admin,
            student=self.student,
        )

        self.user.refresh_from_db()
        self.student.refresh_from_db()

        self.assertEqual(
            self.user.accountStatus,
            User.AccountStatus.LOCKED,
        )

        self.assertFalse(self.user.is_active)
        self.assertTrue(self.user.is_claimed)

        self.assertEqual(
            self.user.password,
            original_password,
        )

        self.assertEqual(self.student.student_id, "STU001")

        self.assertEqual(
            self.student.admission_status,
            Student.AdmissionStatus.ACCEPTED,
        )

        self.assertEqual(
            self.student.eligibility_status,
            Student.EligibilityStatus.ELIGIBLE,
        )

    def test_account_operation_rejects_invalid_linked_account_type(self):
        """Student operations must not administer staff accounts."""

        # Deliberately introduce an invalid legacy relationship
        # by bypassing normal student provisioning.
        Student.objects.filter(
            pk=self.student.pk,
        ).update(
            user_id=self.staff.pk,
        )

        with self.assertRaises(ConflictError):

            StudentService.deactivate_account(
                actor=self.admin,
                student=self.student,
            )

        self.staff.refresh_from_db()

        self.assertTrue(self.staff.is_active)

        self.assertEqual(
            self.staff.accountStatus,
            User.AccountStatus.ACTIVE,
        )

    def test_restore_account_requires_suspended_status(self):

        with self.assertRaises(ConflictError):

            StudentService.restore_account(
                actor=self.admin,
                student=self.student,
            )

        StudentService.suspend_account(
            actor=self.admin,
            student=self.student,
        )

        self.user.refresh_from_db()

        self.assertEqual(
            self.user.accountStatus,
            User.AccountStatus.SUSPENDED,
        )

        self.assertFalse(self.user.is_active)

        StudentService.restore_account(
            actor=self.admin,
            student=self.student,
        )

        self.user.refresh_from_db()

        self.assertEqual(
            self.user.accountStatus,
            User.AccountStatus.ACTIVE,
        )

        self.assertTrue(self.user.is_active)

        # Administrative restoration must not claim an account
        # on behalf of the student.
        self.assertFalse(self.user.is_claimed)


    # ---------------------------------------------------------
    # PERSONAL PROFILE EDITING
    # ---------------------------------------------------------

    def profile_update_values(self, **overrides) -> dict:
        """Return valid personal information for an update operation."""

        return {
            "first_name": "Amara",
            "middle_name": "James",
            "last_name": "Mensah",
            "bio": "Updated student biography.",
            **overrides,
        }

    def test_student_can_update_own_personal_information(self):

        original_name = self.student.full_name

        StudentService.update_profile(
            actor=self.user,
            student=self.student,
            bio="Updated student biography.",
        )

        self.student.refresh_from_db()

        self.assertEqual(
            self.student.bio,
            "Updated student biography.",
        )
        self.assertEqual(self.student.full_name, original_name)
        self.assertEqual(self.student.nationality.code, "LR")
        self.assertEqual(self.student.student_id, "STU001")
        self.assertEqual(
            self.student.admission_status,
            Student.AdmissionStatus.ACCEPTED,
        )
        self.assertEqual(
            self.student.eligibility_status,
            Student.EligibilityStatus.ELIGIBLE,
        )

    def test_student_cannot_change_any_institutional_name(self):

        original_name = self.student.full_name
        original_bio = self.student.bio

        for field_name in (
            "first_name",
            "middle_name",
            "last_name",
        ):
            with self.subTest(field=field_name):

                with self.assertRaises(PermissionDenied):

                    StudentService.update_profile(
                        actor=self.user,
                        student=self.student,
                        bio="Unauthorized update",
                        **{field_name: "Changed"},
                    )

                self.student.refresh_from_db()

                self.assertEqual(
                    self.student.full_name,
                    original_name,
                )
                self.assertEqual(
                    self.student.bio,
                    original_bio,
                )

    def test_admin_can_correct_all_institutional_names(self):

        StudentService.update_profile(
            actor=self.admin,
            student=self.student,
            first_name="  Amelia  ",
            middle_name="Grace",
            last_name="Johnson",
            bio="Corrected profile.",
        )

        self.student.refresh_from_db()

        self.assertEqual(self.student.first_name, "Amelia")
        self.assertEqual(self.student.middle_name, "Grace")
        self.assertEqual(self.student.last_name, "Johnson")

    def test_student_cannot_change_nationality_through_service(self):

        with self.assertRaises(PermissionDenied):

            StudentService.update_profile(
                actor=self.user,
                student=self.student,
                bio="Unauthorized update",
                nationality="CN",
            )

        self.student.refresh_from_db()

        self.assertEqual(
            self.student.nationality.code,
            "LR",
        )

        # No other personal changes should be persisted.
        self.assertEqual(self.student.middle_name, "")

    def test_admin_can_correct_nationality_within_same_population(self):

        with patch.object(
            AssignmentService,
            "flag_eligibility_review",
        ) as review:

            StudentService.update_profile(
                actor=self.admin,
                student=self.student,
                **self.profile_update_values(
                    nationality="GH",
                ),
            )

        self.student.refresh_from_db()

        self.assertEqual(
            self.student.nationality.code,
            "GH",
        )

        review.assert_not_called()

    def test_population_change_flags_existing_assignments_for_review(self):

        with patch.object(
            AssignmentService,
            "flag_eligibility_review",
        ) as review:

            result = StudentService.update_profile(
                actor=self.admin,
                student=self.student,
                **self.profile_update_values(
                    nationality="CN",
                ),
            )

        self.student.refresh_from_db()

        self.assertEqual(
            self.student.nationality.code,
            "CN",
        )

        review.assert_called_once_with(student=result)

    def test_population_change_rolls_back_if_review_fails(self):

        with patch.object(
            AssignmentService,
            "flag_eligibility_review",
            side_effect=ConflictError(
                "Assignment review could not be opened."
            ),
        ):

            with self.assertRaises(ConflictError):

                StudentService.update_profile(
                    actor=self.admin,
                    student=self.student,
                    **self.profile_update_values(
                        nationality="CN",
                    ),
                )

        self.student.refresh_from_db()

        self.assertEqual(self.student.nationality.code, "LR")
        self.assertEqual(self.student.middle_name, "")

    def test_unauthorized_profile_update_does_not_acquire_lock(self):

        with patch.object(
            StudentService,
            "_get_locked_student",
        ) as lock:

            with self.assertRaises(PermissionDenied):

                StudentService.update_profile(
                    actor=self.staff,
                    student=self.student,
                    **self.profile_update_values(),
                )

            lock.assert_not_called()


    # ---------------------------------------------------------
    # ADMISSION STATE TRANSITIONS
    # ---------------------------------------------------------

    def test_admission_transition_matrix(self):
        """Verify every allowed and prohibited admission transition."""

        status = Student.AdmissionStatus

        operations = {
            "accept": StudentService.accept_student,
            "reject": StudentService.reject_student,
            "withdraw": StudentService.withdraw_student,
        }

        # Explicit expectations keep this test independent
        # of the service's transition configuration.
        allowed = {
            (status.PENDING, "accept"): status.ACCEPTED,
            (status.PENDING, "reject"): status.REJECTED,
            (status.PENDING, "withdraw"): status.WITHDRAWN,
            (status.ACCEPTED, "withdraw"): status.WITHDRAWN,
        }

        for source in status.values:

            for action, operation in operations.items():

                with self.subTest(source=source, action=action):

                    Student.objects.filter(
                        pk=self.student.pk,
                    ).update(admission_status=source)

                    self.student.refresh_from_db()

                    expected = allowed.get((source, action))

                    if expected is None:

                        with self.assertRaises(ConflictError):
                            operation(
                                actor=self.admin,
                                student=self.student,
                            )

                        expected = source

                    else:

                        operation(
                            actor=self.admin,
                            student=self.student,
                        )

                    self.student.refresh_from_db()

                    self.assertEqual(
                        self.student.admission_status,
                        expected,
                    )

    def test_admission_transition_checks_fresh_database_state(self):
        """A stale Student instance cannot bypass transition rules."""

        Student.objects.filter(
            pk=self.student.pk,
        ).update(
            admission_status=Student.AdmissionStatus.PENDING,
        )

        self.student.refresh_from_db()

        stale_student = self.student

        StudentService.reject_student(
            actor=self.admin,
            student=stale_student,
        )

        # This instance still represents the earlier pending state.
        with self.assertRaises(ConflictError):

            StudentService.accept_student(
                actor=self.admin,
                student=stale_student,
            )

        self.student.refresh_from_db()

        self.assertEqual(
            self.student.admission_status,
            Student.AdmissionStatus.REJECTED,
        )

    def test_withdrawal_rolls_back_when_assignment_review_fails(self):

        with patch.object(
            AssignmentService,
            "flag_eligibility_review",
            side_effect=ConflictError(
                "Assignment review could not be opened."
            ),
        ):

            with self.assertRaises(ConflictError):

                StudentService.withdraw_student(
                    actor=self.admin,
                    student=self.student,
                )

        self.student.refresh_from_db()

        self.assertEqual(
            self.student.admission_status,
            Student.AdmissionStatus.ACCEPTED,
        )

        self.assertEqual(
            self.student.eligibility_status,
            Student.EligibilityStatus.ELIGIBLE,
        )


    # ---------------------------------------------------------
    # HOUSING ELIGIBILITY DECISIONS
    # ---------------------------------------------------------

    def test_eligibility_change_rejects_stale_expected_status(self):
        """A stale administrative decision must not overwrite a newer one."""

        StudentService.set_eligibility(
            actor=self.admin,
            student=self.student,
            eligibility_status=Student.EligibilityStatus.INELIGIBLE,
        )

        with patch.object(
            AssignmentService,
            "flag_eligibility_review",
        ) as review:

            with self.assertRaises(ConflictError):

                StudentService.set_eligibility(
                    actor=self.admin,
                    student=self.student,
                    eligibility_status=(
                        Student.EligibilityStatus.SUSPENDED
                    ),
                    expected_eligibility_status=(
                        Student.EligibilityStatus.ELIGIBLE
                    ),
                )

            review.assert_not_called()

        self.student.refresh_from_db()

        self.assertEqual(
            self.student.eligibility_status,
            Student.EligibilityStatus.INELIGIBLE,
        )

    def test_unchanged_eligibility_does_not_update_record(self):
        """Submitting the existing status should be a harmless no-op."""

        original_updated_at = self.student.updated_at

        with patch.object(
            StudentService,
            "_save_housing_status",
        ) as save_status:

            StudentService.set_eligibility(
                actor=self.admin,
                student=self.student,
                eligibility_status=Student.EligibilityStatus.ELIGIBLE,
                expected_eligibility_status=(
                    Student.EligibilityStatus.ELIGIBLE
                ),
            )

            save_status.assert_not_called()

        self.student.refresh_from_db()

        self.assertEqual(
            self.student.updated_at,
            original_updated_at,
        )


    # ---------------------------------------------------------
    # ACCOUNT STATE TRANSITIONS
    # ---------------------------------------------------------

    def test_account_transition_matrix(self):
        """Verify every allowed and prohibited account transition."""

        status = User.AccountStatus

        operations = {
            "activate": StudentService.activate_account,
            "lock": StudentService.deactivate_account,
            "suspend": StudentService.suspend_account,
            "restore": StudentService.restore_account,
        }

        allowed = {
            (status.ACTIVE, "lock"): status.LOCKED,
            (status.ACTIVE, "suspend"): status.SUSPENDED,
            (status.LOCKED, "activate"): status.ACTIVE,
            (status.LOCKED, "suspend"): status.SUSPENDED,
            (status.SUSPENDED, "restore"): status.ACTIVE,
        }

        for source in status.values:

            for action, operation in operations.items():

                with self.subTest(source=source, action=action):

                    User.objects.filter(pk=self.user.pk).update(
                        accountStatus=source,
                        is_active=source == status.ACTIVE,
                    )

                    expected = allowed.get((source, action))

                    if expected is None:

                        with self.assertRaises(ConflictError):
                            operation(
                                actor=self.admin,
                                student=self.student,
                            )

                        expected = source

                    else:

                        operation(
                            actor=self.admin,
                            student=self.student,
                        )

                    self.user.refresh_from_db()

                    self.assertEqual(
                        self.user.accountStatus,
                        expected,
                    )

                    self.assertEqual(
                        self.user.is_active,
                        expected == status.ACTIVE,
                    )

    def test_activation_repairs_disabled_active_account(self):
        """Repair inconsistent legacy authentication flags."""

        User.objects.filter(pk=self.user.pk).update(
            accountStatus=User.AccountStatus.ACTIVE,
            is_active=False,
        )

        StudentService.activate_account(
            actor=self.admin,
            student=self.student,
        )

        self.user.refresh_from_db()

        self.assertEqual(
            self.user.accountStatus,
            User.AccountStatus.ACTIVE,
        )
        self.assertTrue(self.user.is_active)

    def test_account_operation_rejects_stale_confirmation(self):

        StudentService.deactivate_account(
            actor=self.admin,
            student=self.student,
        )

        # Suspension is valid for a locked account, but this
        # confirmation was generated while the account was active.
        with self.assertRaises(ConflictError):

            StudentService.suspend_account(
                actor=self.admin,
                student=self.student,
                expected_account_status=User.AccountStatus.ACTIVE,
            )

        self.user.refresh_from_db()

        self.assertEqual(
            self.user.accountStatus,
            User.AccountStatus.LOCKED,
        )
        self.assertFalse(self.user.is_active)

    def test_authentication_backend_enforces_account_restrictions(self):

        password = "StudentLifecyclePassword123!"

        self.user.set_password(password)
        self.user.is_claimed = True

        self.user.save(
            update_fields=["password", "is_claimed"],
        )

        backend = ProfileIdentifierBackend()

        def authenticate_student():
            return backend.authenticate(
                request=None,
                username=self.student.student_id,
                password=password,
            )

        self.assertEqual(authenticate_student(), self.user)

        StudentService.deactivate_account(
            actor=self.admin,
            student=self.student,
        )

        self.assertIsNone(authenticate_student())
        self.assertIsNone(backend.get_user(self.user.pk))

        StudentService.suspend_account(
            actor=self.admin,
            student=self.student,
        )

        self.assertIsNone(authenticate_student())
        self.assertIsNone(backend.get_user(self.user.pk))

        StudentService.restore_account(
            actor=self.admin,
            student=self.student,
        )

        self.assertEqual(authenticate_student(), self.user)
        self.assertEqual(
            backend.get_user(self.user.pk),
            self.user,
        )
        

    def test_student_account_operations_preserve_admin_login(self):
        """
        Reproduce the complete administrator workflow.

        Changing a student's account restrictions must not modify
        the administrator's identity, credentials or ability to
        authenticate after signing out.
        """

        admin_password = "LifecycleTestPassword123!"

        login_url = reverse("accounts:login")
        logout_url = reverse("accounts:logout")
        dashboard_url = reverse("accounts:dashboard")

        original_admin_password_hash = self.admin.password

        def login_admin():
            response = self.client.post(
                login_url,
                {
                    "identifier": self.admin.email,
                    "password": admin_password,
                },
            )

            self.assertRedirects(
                response,
                dashboard_url,
                fetch_redirect_response=False,
            )

            self.assertEqual(
                self.client.session[SESSION_KEY],
                str(self.admin.pk),
            )

        login_admin()

        transitions = (
            ("deactivate-account", "ACTIVE", "LOCKED"),
            ("activate-account", "LOCKED", "ACTIVE"),
            ("suspend-account", "ACTIVE", "SUSPENDED"),
            ("restore-account", "SUSPENDED", "ACTIVE"),
            ("deactivate-account", "ACTIVE", "LOCKED"),
        )

        for action, source, target in transitions:

            with self.subTest(action=action):

                operation_url = reverse(
                    f"profiles:student-{action}",
                    args=[self.student.pk],
                )

                response = self.client.post(
                    operation_url,
                    {
                        "expected_account_status": source,
                    },
                )

                self.assertEqual(response.status_code, 302)

                self.user.refresh_from_db()
                self.admin.refresh_from_db()

                # Only the intended student account should change.
                self.assertEqual(
                    self.user.accountStatus,
                    target,
                )

                self.assertEqual(
                    self.admin.accountStatus,
                    User.AccountStatus.ACTIVE,
                )

                self.assertTrue(self.admin.is_active)
                self.assertTrue(self.admin.is_claimed)
                self.assertTrue(self.admin.is_superuser)

                self.assertEqual(
                    self.admin.password,
                    original_admin_password_hash,
                )

                # Verify actual authentication rather than using
                # force_login, which bypasses password validation.
                response = self.client.post(logout_url)

                self.assertEqual(response.status_code, 302)

                self.assertNotIn(
                    SESSION_KEY,
                    self.client.session,
                )

                login_admin()


    def test_restricted_student_receives_correct_login_feedback(self):

        password = "StudentLifecyclePassword123!"

        self.user.set_password(password)
        self.user.is_claimed = True

        self.user.save(
            update_fields=["password", "is_claimed"],
        )

        StudentService.deactivate_account(
            actor=self.admin,
            student=self.student,
        )

        login_url = reverse("accounts:login")

        credentials = {
            "identifier": self.student.student_id,
            "password": password,
        }

        response = self.client.post(
            login_url,
            credentials,
        )

        self.assertContains(
            response,
            "Your account is locked.",
        )

        self.assertNotIn(
            SESSION_KEY,
            self.client.session,
        )

        StudentService.suspend_account(
            actor=self.admin,
            student=self.student,
        )

        response = self.client.post(
            login_url,
            credentials,
        )

        self.assertContains(
            response,
            "Your account is suspended.",
        )

        self.assertNotIn(
            SESSION_KEY,
            self.client.session,
        )

        StudentService.restore_account(
            actor=self.admin,
            student=self.student,
        )

        response = self.client.post(
            login_url,
            credentials,
        )

        self.assertRedirects(
            response,
            reverse("accounts:dashboard"),
            fetch_redirect_response=False,
        )

        self.assertEqual(
            self.client.session[SESSION_KEY],
            str(self.user.pk),
        )

    # ---------------------------------------------------------
    # LIFECYCLE WORKSPACE INTEGRATION
    # ---------------------------------------------------------

    def test_admin_receives_consolidated_management_workspace(self):
        """Administrative controls belong to one management section."""

        self.client.force_login(self.admin)

        response = self.client.get(self.detail_url)

        self.assertEqual(response.status_code, 200)

        self.assertTemplateUsed(
            response,
            "profiles/students/includes/lifecycle_management.html",
        )

        for section in (
            "lifecycle-management",
            "admission-management",
            "eligibility-management",
            "account-management",
            "identity-removal",
        ):
            with self.subTest(section=section):
                self.assertContains(
                    response,
                    f'id="{section}"',
                    count=1,
                )

        self.assertContains(
            response,
            "All students",
            count=1,
        )

        self.assertContains(
            response,
            'aria-label="Edit profile"',
        )

    def test_admission_actions_render_same_page_modals(self):
        """Every available admission action must have one modal."""

        Student.objects.filter(pk=self.student.pk).update(
            admission_status=Student.AdmissionStatus.PENDING,
        )

        self.client.force_login(self.admin)

        response = self.client.get(self.detail_url)

        actions = response.context["admission_actions"]

        self.assertEqual(len(actions), 3)

        for action in actions:
            with self.subTest(action=action["key"]):

                modal_id = action["modal_id"]

                self.assertContains(
                    response,
                    f'id="{modal_id}"',
                    count=1,
                )

                self.assertContains(
                    response,
                    f'data-bs-target="#{modal_id}"',
                )

                self.assertContains(
                    response,
                    f'action="{self.admission_operation_url(action["key"])}"',
                )

        self.assertTemplateUsed(
            response,
            "profiles/students/includes/admission_modal.html",
        )

    def test_student_profile_excludes_administrative_workspace(self):
        """Self-service must not expose administrative controls."""

        # Establish a claimed student account for authenticated
        # self-service without changing the shared test fixture.
        self.user.set_password("StudentLifecyclePassword123!")
        self.user.is_claimed = True

        self.user.save(
            update_fields=["password", "is_claimed"],
        )

        self.client.force_login(self.user)

        response = self.client.get(self.detail_url)

        self.assertEqual(response.status_code, 200)

        for section in (
            "lifecycle-management",
            "admission-management",
            "eligibility-management",
            "account-management",
            "identity-removal",
        ):
            with self.subTest(section=section):
                self.assertNotContains(
                    response,
                    f'id="{section}"',
                )

        self.assertTemplateNotUsed(
            response,
            "profiles/students/includes/admission_modal.html",
        )

        self.assertContains(
            response,
            'aria-label="Edit profile"',
        )
        
    def test_identity_removal_appears_after_historical_records(self):
        """Keep permanent deletion separate from routine operations."""

        self.client.force_login(self.admin)

        response = self.client.get(self.detail_url)
        content = response.content.decode()

        enrollment_position = content.index(
            'id="enrollment-history"'
        )

        campus_position = content.index(
            'id="campus-history"'
        )

        deletion_position = content.index(
            'id="identity-removal"'
        )

        self.assertLess(enrollment_position, deletion_position)
        self.assertLess(campus_position, deletion_position)
        