
"""HTTP integration tests for individual staff provisioning."""

from datetime import date

from django.contrib.auth import authenticate
from django.test import Client, TestCase
from django.urls import reverse

from apps.accounts.models import User
from apps.accounts.services.claim_service import ClaimService
from apps.accommodations.models import (
    BedConfiguration,
    Building,
    Campus,
)
from apps.core.models.gender_model import Gender
from apps.profiles.staff.forms.staff_forms import StaffProvisioningForm
from apps.profiles.staff.models.staff_models import Staff
from apps.university.models import University
from apps.core.exceptions import ConflictError
from apps.profiles.provisioning.credential_service import (
    CredentialReissueService,
)
from apps.profiles.staff.services.staff_service import StaffService
from apps.profiles.tests.onboarding_helpers import (
    OnboardingJourneyMixin,
)


class StaffProvisioningViewTests(OnboardingJourneyMixin, TestCase):
    """Verify complete staff onboarding and delegated provisioning scope."""

    @classmethod
    def setUpTestData(cls):

        cls.admin = User.objects.create_superuser(
            email="staff-provisioning@example.com",
            password="ProvisioningAdminPassword123!",
        )

        cls.gender, _ = Gender.objects.get_or_create(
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

            buildings.append(
                Building.objects.create(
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
            )

        cls.building, cls.other_building = buildings

        cls.manager = cls.create_staff(
            staff_id="MGR001",
            role=Staff.Role.BUILDING_MANAGER,
        )

        cls.ordinary_staff = cls.create_staff(
            staff_id="STF001",
            role=Staff.Role.BUILDING_STAFF,
        )

        cls.student_account = User.objects.create_student(
            date_of_birth=date(2003, 4, 8),
        )

        cls.student_account.is_claimed = True

        cls.student_account.save(
            update_fields=["is_claimed"],
        )

    @classmethod
    def create_staff(cls, *, staff_id, role):
        """Establish a staff actor with an active, claimed account."""

        account = User.objects.create_staff(
            date_of_birth=date(1990, 1, 1),
            password="StaffActorPassword123!",
        )

        account.is_claimed = True
        account.save(update_fields=["is_claimed"])

        return Staff.objects.create(
            user=account,
            staff_id=staff_id,
            first_name="Existing",
            last_name="Staff",
            gender=cls.gender,
            building=cls.building,
            role=role,
            status=Staff.Status.ACTIVE,
        )

    def setUp(self):

        self.url = reverse("profiles:staff-create")
        self.client.force_login(self.admin)

    def provisioning_data(self, **overrides):
        """Return valid staff provisioning input."""

        return {
            "staff_id": "NEWSTF001",
            "first_name": "Grace",
            "middle_name": "",
            "last_name": "Mensah",
            "gender": self.gender.pk,
            "date_of_birth": "1995-01-01",
            "email": "",
            "campus": self.building.campus_id,
            "building": self.building.pk,
            "role": Staff.Role.BUILDING_STAFF,
            **overrides,
        }

    def assert_no_new_identity(self, original_account_count):
        """Ensure failed provisioning did not leave an orphan account."""

        self.assertEqual(
            User.objects.count(),
            original_account_count,
        )

        self.assertFalse(
            Staff.objects.filter(
                staff_id="NEWSTF001",
            ).exists()
        )

    def test_provisioning_rejects_building_from_another_campus(self):
        campus = type(self.building.campus).objects.create(
            university=self.building.campus.university, name="Fictional South",
            code="D11S", country="LR", timezone="Africa/Monrovia",
        )
        same_name = self.building.name
        destination = type(self.building).objects.create(
            campus=campus, name=same_name, code=self.building.code, building_number=self.building.building_number,
            student_population=self.building.student_population, gender_policy=self.building.gender_policy,
            max_floors=self.building.max_floors, default_bed_configuration=self.building.default_bed_configuration,
        )
        form = self.client.get(self.url).context["form"]
        self.assertIn(campus, form.fields["campus"].queryset)
        self.assertContains(self.client.post(self.url, self.provisioning_data(building=destination.pk)),
                            "Select a building on the chosen campus.")
        self.assertFalse(Staff.objects.filter(staff_id="NEWSTF001").exists())
        response = self.client.post(self.url, self.provisioning_data(
            campus=campus.pk, building=destination.pk,
        ))
        self.assertTemplateUsed(response, "profiles/provisioning/receipt.html")
        self.assertEqual(Staff.objects.get(staff_id="NEWSTF001").building, destination)

    def test_admin_receives_complete_staff_provisioning_form(self):

        before = User.objects.count()

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)

        self.assertTemplateUsed(
            response,
            "profiles/staff/provision.html",
        )

        form = response.context["form"]

        self.assertIsInstance(form, StaffProvisioningForm)

        self.assertEqual(
            set(form.fields),
            {
                "staff_id",
                "first_name",
                "middle_name",
                "last_name",
                "gender",
                "date_of_birth",
                "email",
                "campus",
                "building",
                "role",
            },
        )

        self.assertEqual(
            set(
                form.fields["building"].queryset.values_list(
                    "pk",
                    flat=True,
                )
            ),
            {
                self.building.pk,
                self.other_building.pk,
            },
        )

        self.assertEqual(
            set(value for value, _ in form.fields["role"].choices),
            set(Staff.Role.values),
        )

        self.assert_no_new_identity(before)

    def test_manager_receives_only_authorized_provisioning_choices(self):

        self.client.force_login(self.manager.user)

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)

        form = response.context["form"]

        self.assertEqual(
            list(
                form.fields["building"].queryset.values_list(
                    "pk",
                    flat=True,
                )
            ),
            [self.building.pk],
        )

        self.assertEqual(
            form.initial["building"],
            self.building.pk,
        )

        self.assertEqual(
            list(value for value, _ in form.fields["role"].choices),
            [Staff.Role.BUILDING_STAFF],
        )

    def test_authorized_directory_links_to_staff_provisioning(self):

        for actor in (self.admin, self.manager.user):

            with self.subTest(actor=actor.pk):

                self.client.force_login(actor)

                response = self.client.get(
                    reverse("profiles:staff-list"),
                )

                self.assertContains(
                    response,
                    f'href="{self.url}"',
                )

                self.assertContains(
                    response,
                    'aria-label="Add staff"',
                )
                self.assertContains(response, "data-workspace-dialog")
                
    def test_admin_can_provision_manager_in_an_unoccupied_building(self):

        before = User.objects.count()

        response = self.client.post(
            self.url,
            self.provisioning_data(
                building=self.other_building.pk,
                role=Staff.Role.BUILDING_MANAGER,
            ),
        )

        self.assertTemplateUsed(
            response,
            "profiles/provisioning/receipt.html",
        )

        staff = Staff.objects.get(staff_id="NEWSTF001")
        account = staff.user

        self.assertEqual(User.objects.count(), before + 1)

        self.assertEqual(
            staff.building_id,
            self.other_building.pk,
        )

        self.assertEqual(
            staff.role,
            Staff.Role.BUILDING_MANAGER,
        )

        self.assertEqual(staff.status, Staff.Status.ACTIVE)

        self.assertEqual(
            account.account_type,
            User.AccountType.STAFF,
        )

        # Operational manager authority must not become
        # Django administrative authority.
        self.assertFalse(account.is_staff)
        self.assertFalse(account.is_superuser)
        self.assertFalse(account.is_claimed)

    def test_manager_can_provision_ordinary_staff_in_own_building(self):

        self.client.force_login(self.manager.user)

        response = self.client.post(
            self.url,
            self.provisioning_data(),
        )

        self.assertTemplateUsed(
            response,
            "profiles/provisioning/receipt.html",
        )

        staff = Staff.objects.get(staff_id="NEWSTF001")

        self.assertEqual(
            staff.building_id,
            self.building.pk,
        )

        self.assertEqual(
            staff.role,
            Staff.Role.BUILDING_STAFF,
        )

        self.assertFalse(staff.user.is_claimed)

        profile_url = reverse(
            "profiles:staff-detail",
            kwargs={"pk": staff.pk},
        )

        self.assertContains(
            response,
            f'href="{profile_url}"',
        )

        # A manager must be able to view the profile they provisioned.
        response = self.client.get(profile_url)

        self.assertEqual(response.status_code, 200)

    def test_staff_receipt_contains_valid_claim_credentials(self):

        response = self.client.post(
            self.url,
            self.provisioning_data(),
        )

        self.assertEqual(response.status_code, 200)

        self.assertTemplateUsed(
            response,
            "profiles/provisioning/receipt.html",
        )

        staff = Staff.objects.get(staff_id="NEWSTF001")
        account = staff.user

        password = response.context["temporary_password"]

        self.assertTrue(account.check_password(password))
        self.assertNotEqual(account.password, password)

        self.assertContains(response, password)
        self.assertNotContains(response, account.password)

        self.assertIn("no-store", response["Cache-Control"])

        self.assertEqual(
            response["Referrer-Policy"],
            "no-referrer",
        )

        self.assertEqual(
            response["X-Robots-Tag"],
            "noindex, nofollow",
        )

        self.assertNotContains(
            response,
            "bootstrap.bundle.min.js",
        )

        self.assertNotIn(
            password,
            repr(dict(self.client.session)),
        )

        claimable_account = ClaimService.verify_user_credentials(
            identifier=staff.staff_id,
            temp_password=password,
        )

        self.assertIsNotNone(claimable_account)

        self.assertEqual(
            claimable_account.pk,
            account.pk,
        )

        # A temporary claim credential is not an ordinary
        # login credential before the account has been claimed.
        self.assertIsNone(
            authenticate(
                username=staff.staff_id,
                password=password,
            )
        )

        profile_response = self.client.get(
            reverse(
                "profiles:staff-detail",
                kwargs={"pk": staff.pk},
            )
        )

        self.assertNotContains(
            profile_response,
            password,
        )

        form_response = self.client.get(self.url)

        self.assertNotContains(
            form_response,
            password,
        )
        
    def test_manager_cannot_forge_building_or_manager_role(self):

        self.client.force_login(self.manager.user)

        before = User.objects.count()

        unauthorized_inputs = (
            (
                {"building": self.other_building.pk},
                "building",
            ),
            (
                {"role": Staff.Role.BUILDING_MANAGER},
                "role",
            ),
        )

        for overrides, expected_field in unauthorized_inputs:

            with self.subTest(overrides=overrides):

                response = self.client.post(
                    self.url,
                    self.provisioning_data(**overrides),
                )

                self.assertEqual(response.status_code, 200)

                self.assertTemplateUsed(
                    response,
                    "profiles/staff/provision.html",
                )

                self.assertIn(
                    expected_field,
                    response.context["form"].errors,
                )

                self.assert_no_new_identity(before)

    def test_forged_authentication_fields_cannot_elevate_new_staff(self):

        response = self.client.post(
            self.url,
            self.provisioning_data(
                account_type=User.AccountType.ADMIN,
                is_staff=True,
                is_superuser=True,
                is_claimed=True,
                accountStatus=User.AccountStatus.SUSPENDED,
                status=Staff.Status.SUSPENDED,
                user=str(self.admin.pk),
                temporary_password="ForgedPassword123!",
            ),
        )

        self.assertTemplateUsed(
            response,
            "profiles/provisioning/receipt.html",
        )

        staff = Staff.objects.get(staff_id="NEWSTF001")
        account = staff.user

        self.assertNotEqual(account.pk, self.admin.pk)

        self.assertEqual(
            account.account_type,
            User.AccountType.STAFF,
        )

        self.assertEqual(
            account.accountStatus,
            User.AccountStatus.ACTIVE,
        )

        self.assertEqual(staff.status, Staff.Status.ACTIVE)

        self.assertFalse(account.is_staff)
        self.assertFalse(account.is_superuser)
        self.assertFalse(account.is_claimed)

        self.assertFalse(
            account.check_password("ForgedPassword123!")
        ) 
        
    def test_inactive_building_is_excluded_and_rejected(self):

        Building.objects.filter(
            pk=self.other_building.pk,
        ).update(is_active=False)

        before = User.objects.count()

        response = self.client.get(self.url)

        buildings = response.context["form"].fields[
            "building"
        ].queryset

        self.assertFalse(
            buildings.filter(
                pk=self.other_building.pk,
            ).exists()
        )

        response = self.client.post(
            self.url,
            self.provisioning_data(
                building=self.other_building.pk,
            ),
        )

        self.assertIn(
            "building",
            response.context["form"].errors,
        )

        self.assert_no_new_identity(before)

    def test_manager_of_inactive_building_has_no_provisioning_choices(self):

        Building.objects.filter(
            pk=self.building.pk,
        ).update(is_active=False)

        self.client.force_login(self.manager.user)

        before = User.objects.count()

        response = self.client.get(self.url)

        self.assertFalse(
            response.context["has_available_buildings"],
        )

        self.assertContains(
            response,
            "No active buildings are available",
        )

        response = self.client.post(
            self.url,
            self.provisioning_data(),
        )

        self.assertIn(
            "building",
            response.context["form"].errors,
        )

        self.assert_no_new_identity(before)

    def test_occupied_manager_position_rolls_back_new_account(self):

        before = User.objects.count()

        response = self.client.post(
            self.url,
            self.provisioning_data(
                role=Staff.Role.BUILDING_MANAGER,
            ),
        )

        self.assertEqual(response.status_code, 200)

        self.assertTemplateUsed(
            response,
            "profiles/staff/provision.html",
        )

        self.assertContains(
            response,
            "This building already has an active manager.",
        )

        self.assert_no_new_identity(before)

    def test_duplicate_submission_does_not_create_another_identity(self):

        data = self.provisioning_data()

        response = self.client.post(self.url, data)

        self.assertTemplateUsed(
            response,
            "profiles/provisioning/receipt.html",
        )

        temporary_password = response.context[
            "temporary_password"
        ]

        before = User.objects.count()

        response = self.client.post(self.url, data)

        self.assertTemplateUsed(
            response,
            "profiles/staff/provision.html",
        )

        self.assertTrue(
            response.context["form"].non_field_errors()
        )

        self.assertEqual(User.objects.count(), before)

        self.assertEqual(
            Staff.objects.filter(
                staff_id="NEWSTF001",
            ).count(),
            1,
        )

        self.assertNotContains(
            response,
            temporary_password,
        )
        
    def test_students_and_ordinary_staff_cannot_provision_staff(self):

        before = User.objects.count()

        actors = (
            self.student_account,
            self.ordinary_staff.user,
        )

        for actor in actors:

            with self.subTest(actor=actor.pk):

                self.client.force_login(actor)

                response = self.client.get(self.url)
                self.assertEqual(response.status_code, 403)

                response = self.client.post(
                    self.url,
                    self.provisioning_data(),
                )

                self.assertEqual(response.status_code, 403)

        self.assert_no_new_identity(before)

    def test_staff_provisioning_requires_csrf_token(self):

        client = Client(enforce_csrf_checks=True)
        client.force_login(self.manager.user)

        before = User.objects.count()

        response = client.post(
            self.url,
            self.provisioning_data(),
        )

        self.assertEqual(response.status_code, 403)

        self.assert_no_new_identity(before)

        response = client.get(self.url)

        csrf_token = str(response.context["csrf_token"])

        response = client.post(
            self.url,
            self.provisioning_data(
                csrfmiddlewaretoken=csrf_token,
            ),
        )

        self.assertTemplateUsed(
            response,
            "profiles/provisioning/receipt.html",
        )

        self.assertEqual(User.objects.count(), before + 1)
        
    def provision_test_staff(self):

        response = self.client.post(
            self.url,
            self.provisioning_data(),
        )

        self.assertTemplateUsed(
            response,
            "profiles/provisioning/receipt.html",
        )

        staff = Staff.objects.get(staff_id="NEWSTF001")

        return staff, response.context["temporary_password"]

    def test_admin_can_reissue_staff_credentials(self):

        staff, old_password = self.provision_test_staff()

        token = CredentialReissueService.confirmation_token(
            profile=staff,
            account=staff.user,
        )

        response = self.client.post(
            reverse(
                "profiles:staff-reissue-credentials",
                args=[staff.pk],
            ),
            {"expected_token": token},
        )

        self.assertTemplateUsed(
            response,
            "profiles/provisioning/receipt.html",
        )

        staff.refresh_from_db()

        self.assertFalse(
            staff.user.check_password(old_password)
        )

        self.assertTrue(
            staff.user.check_password(
                response.context["temporary_password"]
            )
        )

        self.assertEqual(
            staff.building_id,
            self.building.pk,
        )

        self.assertEqual(
            staff.role,
            Staff.Role.BUILDING_STAFF,
        )

        self.assertEqual(staff.status, Staff.Status.ACTIVE)
        self.assertFalse(staff.user.is_claimed)

    def test_manager_cannot_reissue_ordinary_staff_credentials(self):

        staff, old_password = self.provision_test_staff()

        token = CredentialReissueService.confirmation_token(
            profile=staff,
            account=staff.user,
        )

        self.client.force_login(self.manager.user)

        response = self.client.get(
            reverse("profiles:staff-detail", args=[staff.pk]),
        )

        self.assertEqual(response.status_code, 200)

        self.assertNotContains(
            response,
            'id="credentialReissueModal"',
        )

        response = self.client.post(
            reverse(
                "profiles:staff-reissue-credentials",
                args=[staff.pk],
            ),
            {"expected_token": token},
        )

        self.assertEqual(response.status_code, 403)

        staff.refresh_from_db()

        self.assertTrue(
            staff.user.check_password(old_password)
        )

    def test_staff_reissue_cannot_bypass_suspension(self):

        staff, _ = self.provision_test_staff()

        token = CredentialReissueService.confirmation_token(
            profile=staff,
            account=staff.user,
        )

        StaffService.suspend_staff(
            actor=self.admin,
            staff=staff,
        )

        with self.assertRaises(ConflictError):
            CredentialReissueService.reissue(
                actor=self.admin,
                profile=staff,
                expected_token=token,
            )

        staff.refresh_from_db()

        self.assertEqual(staff.status, Staff.Status.SUSPENDED)

        self.assertEqual(
            staff.user.accountStatus,
            User.AccountStatus.SUSPENDED,
        )

        self.assertFalse(staff.user.is_active)  

    # ---------------------------------------------------------
    # COMPLETE STAFF ONBOARDING
    # ---------------------------------------------------------

    def test_complete_delegated_staff_onboarding_journey(self):
        """
        A manager provisions ordinary staff, who subsequently
        claims the account and receives limited staff authority.
        """

        self.client.force_login(self.manager.user)

        staff, temporary_password = self.provision_test_staff()

        claimant = self.complete_onboarding(
            profile=staff,
            identifier=staff.staff_id,
            temporary_password=temporary_password,
        )

        profile_url = reverse(
            "profiles:staff-detail",
            args=[staff.pk],
        )

        response = claimant.get(
            reverse("profiles:staff-self"),
        )

        self.assertRedirects(
            response,
            profile_url,
        )

        response = claimant.get(profile_url)

        self.assertEqual(response.status_code, 200)

        self.assertTrue(
            response.context["is_own_staff_profile"]
        )

        self.assertFalse(
            response.context["can_edit_staff"]
        )

        self.assertFalse(
            response.context["can_browse_staff"]
        )

        self.assertNotContains(
            response,
            'id="credentialReissueModal"',
        )

        self.assert_workspace_denied(
            claimant,
            "profiles:student-list",
            "profiles:student-create",
            "profiles:staff-list",
            "profiles:staff-create",
        )

        # The newly activated ordinary staff member cannot
        # inspect the manager's institutional identity.
        response = claimant.get(
            reverse(
                "profiles:staff-detail",
                args=[self.manager.pk],
            )
        )

        self.assertEqual(response.status_code, 404)

        staff.refresh_from_db()

        self.assertEqual(
            staff.role,
            Staff.Role.BUILDING_STAFF,
        )

        self.assertEqual(
            staff.building_id,
            self.building.pk,
        )
        
    def test_complete_building_manager_onboarding_journey(self):
        """
        A newly claimed manager receives building-scoped
        management authority, not system-wide administration.
        """

        response = self.client.post(
            self.url,
            self.provisioning_data(
                building=self.other_building.pk,
                role=Staff.Role.BUILDING_MANAGER,
            ),
        )

        self.assertTemplateUsed(
            response,
            "profiles/provisioning/receipt.html",
        )

        manager = Staff.objects.get(
            staff_id="NEWSTF001",
        )

        claimant = self.complete_onboarding(
            profile=manager,
            identifier=manager.staff_id,
            temporary_password=(
                response.context["temporary_password"]
            ),
        )

        response = claimant.get(
            reverse("profiles:staff-self"),
        )

        self.assertRedirects(
            response,
            reverse(
                "profiles:staff-detail",
                args=[manager.pk],
            ),
        )

        # Directory results must remain restricted to the
        # building assigned during provisioning.
        response = claimant.get(
            reverse("profiles:staff-list"),
        )

        self.assertEqual(response.status_code, 200)

        self.assertEqual(
            {member.pk for member in response.context["staff_members"]},
            {manager.pk},
        )

        response = claimant.get(
            reverse("profiles:staff-create"),
        )

        self.assertEqual(response.status_code, 200)

        form = response.context["form"]

        self.assertEqual(
            list(
                form.fields["building"].queryset.values_list(
                    "pk",
                    flat=True,
                )
            ),
            [self.other_building.pk],
        )

        self.assertEqual(
            [
                value
                for value, _ in form.fields["role"].choices
            ],
            [Staff.Role.BUILDING_STAFF],
        )

        self.assert_workspace_denied(
            claimant,
            "profiles:student-list",
            "profiles:student-create",
        )

        response = claimant.get(
            reverse(
                "profiles:staff-detail",
                args=[self.ordinary_staff.pk],
            )
        )

        self.assertEqual(response.status_code, 404)

        # Claiming must not grant permission to change one's
        # own manager role or institutional identity.
        response = claimant.get(
            reverse(
                "profiles:staff-update",
                args=[manager.pk],
            )
        )

        self.assertEqual(response.status_code, 403)
        
    def test_staff_can_complete_onboarding_after_credential_reissue(self):

        staff, original_password = self.provision_test_staff()

        token = CredentialReissueService.confirmation_token(
            profile=staff,
            account=staff.user,
        )

        response = self.client.post(
            reverse(
                "profiles:staff-reissue-credentials",
                args=[staff.pk],
            ),
            {"expected_token": token},
        )

        self.assertTemplateUsed(
            response,
            "profiles/provisioning/receipt.html",
        )

        replacement_password = response.context[
            "temporary_password"
        ]

        self.assertIsNone(
            ClaimService.verify_user_credentials(
                identifier=staff.staff_id,
                temp_password=original_password,
            )
        )

        claimant = self.complete_onboarding(
            profile=staff,
            identifier=staff.staff_id,
            temporary_password=replacement_password,
        )

        response = claimant.get(
            reverse("profiles:staff-self"),
        )

        self.assertRedirects(
            response,
            reverse(
                "profiles:staff-detail",
                args=[staff.pk],
            ),
        )

        staff.refresh_from_db()

        self.assertEqual(staff.status, Staff.Status.ACTIVE)

        self.assertEqual(
            staff.role,
            Staff.Role.BUILDING_STAFF,
        )

        self.assertEqual(
            staff.building_id,
            self.building.pk,
        )
