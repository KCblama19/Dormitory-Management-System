"""PostgreSQL concurrency tests for staff management workflows."""

from concurrent.futures import ThreadPoolExecutor
from datetime import date
from unittest import skipUnless

from django.db import connection, connections, transaction
from django.db.utils import OperationalError
from django.test import TransactionTestCase

from apps.accounts.models import User
from apps.profiles.student.models.student_models import Student
from apps.profiles.provisioning.service import IdentityProvisioningService
from apps.accounts.services.claim_service import ClaimService
from apps.accommodations.models import (
    BedConfiguration,
    Building,
    Campus,
)
from apps.accommodations.services.building_service import BuildingService
from apps.core.exceptions import (
    ConflictError,
    NotFoundError,
    PermissionDenied,
    ValidationError,
)
from apps.core.models.gender_model import Gender
from apps.profiles.staff.models.staff_models import Staff
from apps.profiles.staff.services.staff_service import (
    StaffService,
    StaffStatusSnapshot,
)
from apps.university.models import University
from apps.profiles.provisioning.credential_service import (
    CredentialReissueService,
)


@skipUnless(
    connection.vendor == "postgresql",
    "Staff concurrency verification requires PostgreSQL.",
)
class StaffConcurrencyTests(TransactionTestCase):
    """Verify staff operations using independent database transactions."""

    def setUp(self):

        self.admin = User.objects.create_superuser(
            email="staff-concurrency@example.com",
            password="ConcurrencyAdminPassword123!",
        )

        self.other_admin = User.objects.create_superuser(
            email="staff-concurrency2@example.com",
            password="ConcurrencyAdminPassword123!",
        )

        self.gender, _ = Gender.objects.get_or_create(
            code="M",
            defaults={"name": "Male"},
        )

        university = University.objects.create(
            code="UNI",
            name="Test University",
        )

        campus = Campus.objects.create(
            university=university,
            code="MAIN",
            name="Main Campus",
            address="University Road",
            city="Taiyuan",
            province="Shanxi",
            country="CN",
            timezone="Asia/Shanghai",
        )

        configuration = BedConfiguration.objects.create(
            name="Two-bed room",
            bed_count=2,
        )

        buildings = []

        for number in (1, 2):
            building = Building.objects.create(
                campus=campus,
                building_number=str(number),
                name=f"Dormitory {number}",
                code=f"DORM{number}",
                student_population=(
                    Building.StudentPopulation.INTERNATIONAL
                ),
                gender_policy=Building.GenderPolicy.MALE_ONLY,
                allocation_strategy=(
                    Building.AllocationStrategy.AUTOMATIC
                ),
                max_floors=1,
                default_bed_configuration=configuration,
            )

            buildings.append(building)

        self.source, self.destination = buildings

        self.manager = self.create_staff(
            staff_id="CONM001",
            building=self.source,
            role=Staff.Role.BUILDING_MANAGER,
            claimed=True,
        )

        self.staff = self.create_staff(
            staff_id="CONS001",
            building=self.source,
        )

        self.candidate_one = self.create_staff(
            staff_id="CONS002",
            building=self.destination,
        )

        self.candidate_two = self.create_staff(
            staff_id="CONS003",
            building=self.destination,
        )

    def create_staff(
        self,
        *,
        staff_id,
        building,
        role=Staff.Role.BUILDING_STAFF,
        claimed=False,
    ) -> Staff:
        """Create a staff identity with consistent active states."""

        account = User.objects.create_staff(
            date_of_birth=date(1990, 1, 1),
        )

        account.is_claimed = claimed
        account.save(update_fields=["is_claimed"])

        return Staff.objects.create(
            user=account,
            staff_id=staff_id,
            first_name="Concurrency",
            last_name="Staff",
            gender=self.gender,
            building=building,
            role=role,
            status=Staff.Status.ACTIVE,
        )

    @staticmethod
    def _competing_transaction(operation):
        """Execute an operation on a separate database connection."""

        database = connections["default"]

        try:
            with transaction.atomic(using="default"):

                with database.cursor() as cursor:
                    cursor.execute(
                        "SET LOCAL lock_timeout = '1000ms'"
                    )

                    cursor.execute(
                        "SET LOCAL statement_timeout = '5000ms'"
                    )

                return operation()

        finally:
            database.close()

    def assert_lock_conflict(self, operation):
        """Require a PostgreSQL lock timeout from a competing operation."""

        with ThreadPoolExecutor(max_workers=1) as executor:

            future = executor.submit(
                self._competing_transaction,
                operation,
            )

            with self.assertRaises(OperationalError) as error:
                future.result(timeout=10)

        cause = error.exception.__cause__

        sqlstate = (
            getattr(cause, "sqlstate", None)
            or getattr(cause, "pgcode", None)
        )

        self.assertEqual(
            sqlstate,
            "55P03",
            "Expected a PostgreSQL lock-acquisition timeout.",
        )

    def snapshot(self, staff):
        """Capture the current persisted lifecycle confirmation state."""

        staff.refresh_from_db()

        return StaffStatusSnapshot.from_staff(
            staff,
            staff.user,
        )

    def delete_staff(self, staff):
        return StaffService.delete_staff(
            actor=self.admin,
            staff=staff,
            confirmation_staff_id=staff.staff_id,
        )

    # ---------------------------------------------------------
    # MANAGER POSITION CONCURRENCY
    # ---------------------------------------------------------

    def test_concurrent_promotions_cannot_create_two_active_managers(self):

        def promote_second_candidate():
            return StaffService.change_role(
                actor=self.other_admin,
                staff=self.candidate_two,
                role=Staff.Role.BUILDING_MANAGER,
                expected_role=Staff.Role.BUILDING_STAFF,
                expected_building_id=self.destination.pk,
            )

        with transaction.atomic():

            StaffService.change_role(
                actor=self.admin,
                staff=self.candidate_one,
                role=Staff.Role.BUILDING_MANAGER,
                expected_role=Staff.Role.BUILDING_STAFF,
                expected_building_id=self.destination.pk,
            )

            self.assert_lock_conflict(
                promote_second_candidate,
            )

        # The competing promotion must discover the occupied
        # manager position after the first transaction commits.
        with self.assertRaises(ConflictError):
            promote_second_candidate()

        self.candidate_one.refresh_from_db()
        self.candidate_two.refresh_from_db()

        self.assertEqual(
            self.candidate_one.role,
            Staff.Role.BUILDING_MANAGER,
        )

        self.assertEqual(
            self.candidate_two.role,
            Staff.Role.BUILDING_STAFF,
        )

        self.assertEqual(
            Staff.objects.filter(
                building=self.destination,
                role=Staff.Role.BUILDING_MANAGER,
                status=Staff.Status.ACTIVE,
            ).count(),
            1,
        )

    # ---------------------------------------------------------
    # STAFF LIFECYCLE CONCURRENCY
    # ---------------------------------------------------------

    def test_concurrent_activation_cannot_bypass_suspension(self):

        StaffService.deactivate_staff(
            actor=self.admin,
            staff=self.staff,
        )

        confirmation = self.snapshot(self.staff)

        def activate_staff():
            return StaffService.activate_staff(
                actor=self.other_admin,
                staff=self.staff,
                expected_state=confirmation,
            )

        with transaction.atomic():

            StaffService.suspend_staff(
                actor=self.admin,
                staff=self.staff,
                expected_state=confirmation,
            )

            self.assert_lock_conflict(activate_staff)

        with self.assertRaises(ConflictError):
            activate_staff()

        self.staff.refresh_from_db()
        self.staff.user.refresh_from_db()

        self.assertEqual(
            self.staff.status,
            Staff.Status.SUSPENDED,
        )

        self.assertEqual(
            self.staff.user.accountStatus,
            User.AccountStatus.SUSPENDED,
        )

        self.assertFalse(
            self.staff.user.is_active,
        )

    # ---------------------------------------------------------
    # BUILDING RESPONSIBILITY CONCURRENCY
    # ---------------------------------------------------------

    def test_building_deactivation_blocks_staff_transfer(self):

        def transfer_staff():
            return StaffService.transfer_staff(
                actor=self.other_admin,
                staff=self.staff,
                new_building=self.destination,
                expected_role=Staff.Role.BUILDING_STAFF,
                expected_building_id=self.source.pk,
            )

        with transaction.atomic():

            BuildingService.deactivate_building(
                actor=self.admin,
                building=self.destination,
            )

            self.assert_lock_conflict(transfer_staff)

        with self.assertRaises(ConflictError):
            transfer_staff()

        self.destination.refresh_from_db()
        self.staff.refresh_from_db()

        self.assertFalse(self.destination.is_active)

        self.assertEqual(
            self.staff.building_id,
            self.source.pk,
        )
        
    # ---------------------------------------------------------
    # ACCOUNT CLAIMING CONCURRENCY
    # ---------------------------------------------------------

    def prepare_claim(self, staff):

        account = staff.user

        account.set_password("TemporaryStaffPassword123!")
        account.save(update_fields=["password"])

        expected_auth_hash = account.get_session_auth_hash()

        def claim_account():
            return ClaimService.update_user_password(
                user=account,
                new_password="PermanentStaffPassword456!",
                expected_auth_hash=expected_auth_hash,
            )

        return claim_account

    def test_deactivation_blocks_concurrent_account_claim(self):

        claim_account = self.prepare_claim(self.staff)

        with transaction.atomic():

            StaffService.deactivate_staff(
                actor=self.admin,
                staff=self.staff,
            )

            self.assert_lock_conflict(claim_account)

        # The retry observes the newly locked account.
        self.assertIsNone(claim_account())

        self.staff.refresh_from_db()
        self.staff.user.refresh_from_db()

        self.assertEqual(
            self.staff.status,
            Staff.Status.INACTIVE,
        )

        self.assertEqual(
            self.staff.user.accountStatus,
            User.AccountStatus.LOCKED,
        )

        self.assertFalse(self.staff.user.is_claimed)

    def test_successful_claim_prevents_subsequent_identity_deletion(self):

        claim_account = self.prepare_claim(self.staff)

        def deactivate_staff():
            return StaffService.deactivate_staff(
                actor=self.other_admin,
                staff=self.staff,
            )

        with transaction.atomic():

            claimed_account = claim_account()

            self.assertIsNotNone(claimed_account)
            self.assertTrue(claimed_account.is_claimed)

            self.assert_lock_conflict(deactivate_staff)

        deactivate_staff()

        # Deactivation does not erase the successful claim.
        with self.assertRaises(ConflictError):
            self.delete_staff(self.staff)

        self.staff.refresh_from_db()
        self.staff.user.refresh_from_db()

        self.assertTrue(self.staff.user.is_claimed)

        self.assertEqual(
            self.staff.status,
            Staff.Status.INACTIVE,
        )



    # ---------------------------------------------------------
    # PROTECTED DELETION CONCURRENCY
    # ---------------------------------------------------------

    def test_activation_blocks_concurrent_identity_deletion(self):

        StaffService.deactivate_staff(
            actor=self.admin,
            staff=self.staff,
        )

        with transaction.atomic():

            StaffService.activate_staff(
                actor=self.admin,
                staff=self.staff,
            )

            self.assert_lock_conflict(
                lambda: self.delete_staff(self.staff),
            )

        with self.assertRaises(ConflictError):
            self.delete_staff(self.staff)

        self.staff.refresh_from_db()
        self.staff.user.refresh_from_db()

        self.assertEqual(
            self.staff.status,
            Staff.Status.ACTIVE,
        )

        self.assertTrue(self.staff.user.is_active)

    def test_identity_deletion_blocks_concurrent_activation(self):

        StaffService.deactivate_staff(
            actor=self.admin,
            staff=self.staff,
        )

        staff_pk = self.staff.pk
        user_pk = self.staff.user_id

        def activate_staff():
            return StaffService.activate_staff(
                actor=self.other_admin,
                staff=self.staff,
            )

        with transaction.atomic():

            self.delete_staff(self.staff)

            self.assert_lock_conflict(activate_staff)

        with self.assertRaises(NotFoundError):
            activate_staff()

        self.assertFalse(
            Staff.objects.filter(pk=staff_pk).exists()
        )

        self.assertFalse(
            User.objects.filter(pk=user_pk).exists()
        )

    def test_concurrent_deletion_requests_remove_identity_once(self):

        StaffService.deactivate_staff(
            actor=self.admin,
            staff=self.staff,
        )

        staff_pk = self.staff.pk
        user_pk = self.staff.user_id

        def competing_deletion():
            return StaffService.delete_staff(
                actor=self.other_admin,
                staff=self.staff,
                confirmation_staff_id=self.staff.staff_id,
            )

        with transaction.atomic():

            self.delete_staff(self.staff)

            self.assert_lock_conflict(competing_deletion)

        with self.assertRaises(NotFoundError):
            competing_deletion()

        self.assertFalse(
            Staff.objects.filter(pk=staff_pk).exists()
        )

        self.assertFalse(
            User.objects.filter(pk=user_pk).exists()
        )


    # ---------------------------------------------------------
    # DELEGATED MANAGEMENT AUTHORIZATION CONCURRENCY
    # ---------------------------------------------------------

    def test_manager_demotion_blocks_concurrent_identity_correction(self):

        actor = self.manager.user

        # Intentionally retain the old relationship in memory.
        # The service must not authorize using this cached profile.
        self.assertEqual(
            actor.staff_profile.role,
            Staff.Role.BUILDING_MANAGER,
        )

        def correct_identity():
            return StaffService.update_staff(
                actor=actor,
                staff=self.staff,
                first_name="Unauthorized correction",
                middle_name="",
                last_name=self.staff.last_name,
                gender=self.gender,
            )

        with transaction.atomic():

            StaffService.change_role(
                actor=self.admin,
                staff=self.manager,
                role=Staff.Role.BUILDING_STAFF,
            )

            self.assert_lock_conflict(correct_identity)

        # The former manager still holds an earlier in-memory
        # account, but the service must use the committed role.
        with self.assertRaises(PermissionDenied):
            correct_identity()

        self.staff.refresh_from_db()
        self.manager.refresh_from_db()

        self.assertEqual(
            self.staff.first_name,
            "Concurrency",
        )

        self.assertEqual(
            self.manager.role,
            Staff.Role.BUILDING_STAFF,
        )

    def test_manager_suspension_blocks_concurrent_staff_management(self):

        actor = self.manager.user

        self.assertEqual(
            actor.staff_profile.status,
            Staff.Status.ACTIVE,
        )

        def deactivate_staff():
            return StaffService.deactivate_staff(
                actor=actor,
                staff=self.staff,
            )

        with transaction.atomic():

            StaffService.suspend_staff(
                actor=self.admin,
                staff=self.manager,
            )

            self.assert_lock_conflict(deactivate_staff)

        with self.assertRaises(PermissionDenied):
            deactivate_staff()

        self.staff.refresh_from_db()
        self.staff.user.refresh_from_db()

        self.assertEqual(
            self.staff.status,
            Staff.Status.ACTIVE,
        )

        self.assertTrue(self.staff.user.is_active)

    def test_demoted_manager_cannot_create_staff_using_cached_authority(self):

        actor = self.manager.user

        self.assertEqual(
            actor.staff_profile.role,
            Staff.Role.BUILDING_MANAGER,
        )

        account = User.objects.create_staff(
            date_of_birth=date(1990, 1, 1),
        )

        StaffService.change_role(
            actor=self.admin,
            staff=self.manager,
            role=Staff.Role.BUILDING_STAFF,
        )

        with self.assertRaises(PermissionDenied):

            StaffService.create_staff(
                actor=actor,
                user=account,
                staff_id="CONNEW001",
                first_name="New",
                middle_name="",
                last_name="Staff",
                gender=self.gender,
                building=self.source,
                role=Staff.Role.BUILDING_STAFF,
            )

        self.assertFalse(
            Staff.objects.filter(user=account).exists()
        )


    # ---------------------------------------------------------
    # INSTITUTIONAL PROVISIONING CONCURRENCY
    # ---------------------------------------------------------

    def test_provisioning_serializes_cross_role_identifier_creation(self):

        identifier = "SHARED001"

        # The legacy profile-creation path must participate in
        # the same lock protocol as complete provisioning.
        legacy_account = User.objects.create_staff(
            date_of_birth=date(1990, 1, 1),
        )

        def create_staff_profile():
            return StaffService.create_staff(
                actor=self.other_admin,
                user=legacy_account,
                staff_id=identifier,
                first_name="Test",
                middle_name="",
                last_name="Staff",
                gender=self.gender,
                building=self.destination,
            )

        with transaction.atomic():

            result = IdentityProvisioningService.provision_student(
                actor=self.admin,
                student_id=identifier,
                first_name="Test",
                last_name="Student",
                gender=self.gender,
                nationality="LR",
                date_of_birth=date(2003, 4, 8),
            )

            self.assert_lock_conflict(create_staff_profile)

        # After the first transaction commits, the retry must
        # discover the identifier in the opposite profile table.
        with self.assertRaises(ConflictError):
            create_staff_profile()

        self.assertTrue(
            Student.objects.filter(pk=result.profile.pk).exists()
        )

        self.assertFalse(
            Staff.objects.filter(staff_id=identifier).exists()
        )

        self.assertFalse(
            Staff.objects.filter(user=legacy_account).exists()
        )

    def test_concurrent_provisioning_cannot_duplicate_email(self):

        email = "Concurrent@example.com"

        def provision_staff():
            return IdentityProvisioningService.provision_staff(
                actor=self.other_admin,
                staff_id="EMAIL002",
                first_name="Test",
                last_name="Staff",
                gender=self.gender,
                building=self.destination,
                date_of_birth=date(1990, 1, 1),
                email="concurrent@example.com",
            )

        with transaction.atomic():

            IdentityProvisioningService.provision_student(
                actor=self.admin,
                student_id="EMAIL001",
                first_name="Test",
                last_name="Student",
                gender=self.gender,
                nationality="LR",
                date_of_birth=date(2003, 4, 8),
                email=email,
            )

            self.assert_lock_conflict(provision_staff)

        with self.assertRaises(ValidationError):
            provision_staff()

        self.assertEqual(
            User.objects.filter(
                email__iexact=email,
            ).count(),
            1,
        )

        self.assertFalse(
            Staff.objects.filter(staff_id="EMAIL002").exists()
        )

    # ---------------------------------------------------------
    # CREDENTIAL REISSUE CONCURRENCY
    # ---------------------------------------------------------

    def test_credential_reissue_blocks_concurrent_account_claim(self):

        claim_account = self.prepare_claim(self.staff)

        self.staff.refresh_from_db()

        token = CredentialReissueService.confirmation_token(
            profile=self.staff,
            account=self.staff.user,
        )

        with transaction.atomic():

            result = CredentialReissueService.reissue(
                actor=self.admin,
                profile=self.staff,
                expected_token=token,
            )

            self.assert_lock_conflict(claim_account)

        # The claim operation must reject its stale credential proof.
        self.assertIsNone(claim_account())

        self.staff.refresh_from_db()

        self.assertFalse(self.staff.user.is_claimed)

        self.assertTrue(
            self.staff.user.check_password(
                result.temporary_password,
            )
        )

    def test_completed_claim_blocks_concurrent_credential_reissue(self):

        claim_account = self.prepare_claim(self.staff)

        self.staff.refresh_from_db()

        token = CredentialReissueService.confirmation_token(
            profile=self.staff,
            account=self.staff.user,
        )

        def reissue_credentials():
            return CredentialReissueService.reissue(
                actor=self.other_admin,
                profile=self.staff,
                expected_token=token,
            )

        with transaction.atomic():

            claimed_account = claim_account()

            self.assertIsNotNone(claimed_account)
            self.assertTrue(claimed_account.is_claimed)

            self.assert_lock_conflict(reissue_credentials)

        with self.assertRaises(ConflictError):
            reissue_credentials()

        self.staff.refresh_from_db()

        self.assertTrue(self.staff.user.is_claimed)

        self.assertTrue(
            self.staff.user.check_password(
                "PermanentStaffPassword456!",
            )
        )
        