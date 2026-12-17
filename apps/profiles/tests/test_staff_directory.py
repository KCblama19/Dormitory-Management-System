"""Integration and query-performance tests for the staff directory."""

from datetime import date
from urllib.parse import urlencode
from unittest.mock import patch
from dataclasses import asdict

from django.contrib.auth import SESSION_KEY
from django.contrib.admin.models import ADDITION, LogEntry
from django.contrib.contenttypes.models import ContentType
from django.db import IntegrityError
from django.db.models.deletion import ProtectedError
from django.utils import timezone

from django.test import RequestFactory, TestCase
from django.urls import reverse
from django.test import Client, RequestFactory, TestCase
from apps.core.exceptions import (
    PermissionDenied, 
    ConflictError,
    ValidationError,
)

from apps.accounts.backends.profile_identifier_backend import (
    ProfileIdentifierBackend,
)
from apps.accounts.models import User
from apps.accommodations.models import (
    BedConfiguration, 
    Building, 
    Campus
)
from apps.assignments.models.allocation_request import AllocationRequest
from apps.core.models.gender_model import Gender
from apps.profiles.staff.models.staff_models import Staff

from apps.profiles.views.staff.staff_views import (
    StaffDetailView,
    StaffListView,
)
from apps.university.models import University

from apps.profiles.staff.services.staff_service import (
    StaffService,
    StaffStatusSnapshot,
)

class StaffDirectoryTests(TestCase):
    """Verify scoped discovery, filtering, metrics and profile access."""

    @classmethod
    def setUpTestData(cls):
        cls.admin = User.objects.create_superuser(
            email="staff-directory@example.com",
            password="DirectoryTestPassword123!",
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

        cls.buildings = []

        for number in (1, 2):
            building = Building.objects.create(
                campus=campus,
                building_number=str(number),
                name=f"Dormitory {number}",
                code=f"DORM{number}",
                student_population=Building.StudentPopulation.INTERNATIONAL,
                gender_policy=Building.GenderPolicy.MALE_ONLY,
                allocation_strategy=Building.AllocationStrategy.AUTOMATIC,
                max_floors=1,
                default_bed_configuration=configuration,
            )
            cls.buildings.append(building)

        cls.building, cls.other_building = cls.buildings

        cls.manager = cls.create_staff(
            staff_id="STF0001",
            first_name="Daniel",
            last_name="Johnson",
            building=cls.building,
            role=Staff.Role.BUILDING_MANAGER,
        )

        cls.staff_member = cls.create_staff(
            staff_id="STF0002",
            first_name="Grace",
            last_name="Mensah",
            building=cls.building,
            email="grace@example.com",
        )

        cls.other_manager = cls.create_staff(
            staff_id="STF0003",
            first_name="Samuel",
            last_name="Doe",
            building=cls.other_building,
            role=Staff.Role.BUILDING_MANAGER,
        )

        cls.inactive_staff = cls.create_staff(
            staff_id="STF0004",
            first_name="Peter",
            last_name="Brown",
            building=cls.other_building,
            status=Staff.Status.INACTIVE,
            account_status=User.AccountStatus.LOCKED,
            is_claimed=False,
        )

    @classmethod
    def create_staff(
        cls,
        *,
        staff_id,
        first_name,
        last_name,
        building,
        role=Staff.Role.BUILDING_STAFF,
        status=Staff.Status.ACTIVE,
        account_status=User.AccountStatus.ACTIVE,
        is_claimed=True,
        email=None,
    ) -> Staff:
        """Create a persisted staff identity for directory tests."""

        user = User.objects.create_staff(
            date_of_birth=date(1990, 1, 1),
        )

        user.email = email
        user.is_claimed = is_claimed
        user.accountStatus = account_status
        user.is_active = account_status == User.AccountStatus.ACTIVE

        user.save(
            update_fields=[
                "email",
                "is_claimed",
                "accountStatus",
                "is_active",
            ],
        )

        return Staff.objects.create(
            user=user,
            staff_id=staff_id,
            first_name=first_name,
            last_name=last_name,
            gender=cls.gender,
            building=building,
            role=role,
            status=status,
        )

    def setUp(self):
        self.list_url = reverse("profiles:staff-list")

    def test_staff_edit_dialog_checks_building_scope_and_returns_with_filters(self):
        origin = self.list_url + "?q=Grace&page=1"
        edit = reverse("profiles:staff-update", args=[self.staff_member.pk])
        url = f"{edit}?{urlencode({'dialog_origin': origin})}"
        data = {
            "workspace-dialog-first_name": "Grace",
            "workspace-dialog-last_name": "Harper",
            "workspace-dialog-gender": self.gender.pk,
        }

        self.client.force_login(self.other_manager.user)
        self.assertEqual(self.client.get(url, HTTP_X_WORKSPACE_DIALOG="1").status_code, 404)
        self.assertEqual(self.client.post(url, data).status_code, 404)

        self.client.force_login(self.manager.user)
        self.assertTemplateUsed(self.client.get(edit), "profiles/staff/edit.html")
        fragment = self.client.get(url, HTTP_X_WORKSPACE_DIALOG="1")
        self.assertTemplateUsed(fragment, "includes/workspace_form_dialog.html")
        self.assertContains(fragment, f'<option value="{self.gender.pk}" selected>Male</option>', html=True)
        response = self.client.post(url, data)
        self.assertRedirects(response, origin)
        self.staff_member.refresh_from_db()
        self.assertEqual(self.staff_member.last_name, "Harper")
        self.assertEqual(self.staff_member.building, self.building)

        untrusted = f"{edit}?{urlencode({'dialog_origin': '//example.test/'})}"
        self.assertTemplateUsed(
            self.client.get(untrusted, HTTP_X_WORKSPACE_DIALOG="1"),
            "profiles/staff/edit.html",
        )

    def assert_matching_staff(self, filters, expected):
        response = self.client.get(self.list_url, filters)

        self.assertEqual(response.status_code, 200)

        self.assertCountEqual(
            [staff.pk for staff in response.context["staff_members"]],
            [staff.pk for staff in expected],
        )

        return response

    # ---------------------------------------------------------
    # DIRECTORY AUTHORIZATION AND SCOPE
    # ---------------------------------------------------------

    def test_admin_receives_institution_wide_directory(self):
        self.client.force_login(self.admin)

        response = self.assert_matching_staff(
            {},
            [
                self.manager,
                self.staff_member,
                self.other_manager,
                self.inactive_staff,
            ],
        )

        self.assertEqual(
            response.context["staff_summary"],
            {"total": 4, "managers": 2, "active": 3},
        )

        self.assertTemplateUsed(response, "profiles/staff/list.html")
        self.assertContains(response, "bi-eye")

    def test_manager_receives_only_own_building_records_and_metrics(self):
        self.client.force_login(self.manager.user)

        response = self.assert_matching_staff(
            {},
            [self.manager, self.staff_member],
        )

        self.assertEqual(
            response.context["staff_summary"],
            {"total": 2, "managers": 1, "active": 2},
        )

        building_options = (
            response.context["filter_form"]
            .fields["building"]
            .queryset
        )

        self.assertEqual(
            list(building_options.values_list("pk", flat=True)),
            [self.building.pk],
        )

        self.assertNotContains(response, self.other_manager.full_name)

    def test_manager_cannot_filter_an_unauthorized_building(self):
        self.client.force_login(self.manager.user)

        response = self.assert_matching_staff(
            {"building": self.other_building.pk},
            [],
        )

        self.assertIn(
            "building",
            response.context["filter_form"].errors,
        )

        # Invalid filters cannot disclose institution-wide metrics.
        self.assertEqual(
            response.context["staff_summary"]["total"],
            2,
        )

    def test_ordinary_staff_cannot_access_directory(self):
        self.client.force_login(self.staff_member.user)

        response = self.client.get(self.list_url)

        self.assertEqual(response.status_code, 403)

    def test_manager_cannot_view_another_buildings_staff_profile(self):
        self.client.force_login(self.manager.user)

        detail_url = reverse(
            "profiles:staff-detail",
            args=[self.other_manager.pk],
        )

        response = self.client.get(detail_url)

        self.assertEqual(response.status_code, 404)

    # ---------------------------------------------------------
    # SEARCH AND FILTERING
    # ---------------------------------------------------------

    def test_search_matches_names_identifiers_email_and_building(self):
        self.client.force_login(self.admin)

        cases = (
            ("Grace Mensah", [self.staff_member]),
            ("STF0001", [self.manager]),
            ("grace@example.com", [self.staff_member]),
            ("Grace DORM1", [self.staff_member]),
            ("DORM2", [self.other_manager, self.inactive_staff]),
        )

        for term, expected in cases:
            with self.subTest(term=term):
                self.assert_matching_staff({"q": term}, expected)

    def test_directory_filters_can_be_combined(self):
        self.client.force_login(self.admin)

        self.assert_matching_staff(
            {
                "role": Staff.Role.BUILDING_STAFF,
                "building": self.other_building.pk,
                "status": Staff.Status.INACTIVE,
                "account_status": User.AccountStatus.LOCKED,
                "claim_status": "unclaimed",
            },
            [self.inactive_staff],
        )

    def test_invalid_filter_returns_no_records(self):
        self.client.force_login(self.admin)

        response = self.assert_matching_staff(
            {"role": "INVALID"},
            [],
        )

        self.assertContains(response, "Invalid filter values")
        self.assertIn("role", response.context["filter_form"].errors)

    def test_summary_metrics_are_independent_of_filters(self):
        self.client.force_login(self.admin)

        response = self.assert_matching_staff(
            {"role": Staff.Role.BUILDING_MANAGER},
            [self.manager, self.other_manager],
        )

        self.assertEqual(
            response.context["staff_summary"],
            {"total": 4, "managers": 2, "active": 3},
        )

        self.assertEqual(response.context["paginator"].count, 2)

    # ---------------------------------------------------------
    # PAGINATION AND PERFORMANCE
    # ---------------------------------------------------------

    def test_pagination_preserves_search_and_filters(self):
        self.client.force_login(self.admin)

        filters = {
            "q": "Main Campus",
            "role": Staff.Role.BUILDING_MANAGER,
        }

        with patch.object(StaffListView, "paginate_by", 1):
            response = self.client.get(self.list_url, filters)

            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.context["paginator"].count, 2)

            self.assertContains(
                response,
                "role=BUILDING_MANAGER&amp;page=2",
            )

            first_staff = response.context["staff_members"][0]

            response = self.client.get(
                self.list_url,
                {**filters, "page": 2},
            )

            self.assertEqual(response.context["page_obj"].number, 2)

            second_staff = response.context["staff_members"][0]

            self.assertCountEqual(
                [first_staff.pk, second_staff.pk],
                [self.manager.pk, self.other_manager.pk],
            )

    def test_directory_loads_related_information_in_one_query(self):
        request = RequestFactory().get(self.list_url)
        request.user = self.admin

        view = StaffListView()
        view.setup(request)

        queryset = view.get_queryset()

        # Measure row retrieval separately from the paginator count,
        # summary aggregation and building-filter choices.
        with self.assertNumQueries(1):
            staff_members = list(queryset)

            for staff_member in staff_members:
                _ = staff_member.user.email
                _ = staff_member.gender.name
                _ = staff_member.building.name
                _ = staff_member.building.campus.name
                _ = staff_member.building.campus.university.name

        self.assertEqual(len(staff_members), 4)

    def test_view_icon_leads_to_existing_staff_profile(self):
        self.client.force_login(self.admin)

        detail_url = reverse(
            "profiles:staff-detail",
            args=[self.staff_member.pk],
        )

        response = self.client.get(self.list_url)

        self.assertContains(response, f'href="{detail_url}"')
        self.assertContains(
            response,
            f'aria-label="View profile for {self.staff_member.full_name}"',
        )

        response = self.client.get(detail_url)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.context["staff_member"],
            self.staff_member,
        )

    # ---------------------------------------------------------
    # STAFF PROFILE WORKSPACE AND SELF-SERVICE
    # ---------------------------------------------------------

    def staff_detail_url(self, staff_member):
        """Resolve the detail route for a staff profile."""

        return reverse(
            "profiles:staff-detail",
            args=[staff_member.pk],
        )

    def test_admin_receives_complete_staff_profile_workspace(self):
        self.client.force_login(self.admin)

        response = self.client.get(
            self.staff_detail_url(self.staff_member),
        )

        self.assertEqual(response.status_code, 200)

        self.assertTrue(response.context["can_browse_staff"])
        self.assertFalse(response.context["is_own_staff_profile"])

        components = (
            "profile_header",
            "personal_information",
            "contact_information",
            "building_responsibility",
            "account_information",
        )

        for component in components:
            with self.subTest(component=component):
                self.assertTemplateUsed(
                    response,
                    f"profiles/staff/includes/{component}.html",
                )

        self.assertContains(response, self.staff_member.full_name)
        self.assertContains(response, self.staff_member.staff_id)
        self.assertContains(response, self.staff_member.user.email)
        self.assertContains(response, self.building.name)
        self.assertContains(response, self.building.campus.name)
        self.assertContains(
            response,
            self.building.campus.university.name,
        )

    def test_staff_self_profile_redirect(self):
        """Managers and ordinary staff can discover their own profiles."""

        for staff_member in (self.manager, self.staff_member):
            with self.subTest(role=staff_member.role):
                self.client.force_login(staff_member.user)

                response = self.client.get(
                    reverse("profiles:staff-self"),
                )

                self.assertRedirects(
                    response,
                    self.staff_detail_url(staff_member),
                )

    def test_ordinary_staff_can_view_own_profile_without_directory_access(self):
        self.client.force_login(self.staff_member.user)

        response = self.client.get(
            self.staff_detail_url(self.staff_member),
        )

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context["is_own_staff_profile"])
        self.assertFalse(response.context["can_browse_staff"])

        self.assertNotContains(response, "All staff")
        self.assertContains(response, "My profile")

        response = self.client.get(self.list_url)

        self.assertEqual(response.status_code, 403)

    def test_ordinary_staff_cannot_view_another_staff_profile(self):
        """Even staff assigned to the same building remain inaccessible."""

        self.client.force_login(self.staff_member.user)

        for target in (self.manager, self.other_manager):
            with self.subTest(target=target.staff_id):
                response = self.client.get(
                    self.staff_detail_url(target),
                )

                self.assertEqual(response.status_code, 404)

    def test_staff_self_profile_does_not_grant_mutation_access(self):
        self.client.force_login(self.staff_member.user)

        update_url = reverse(
            "profiles:staff-update",
            args=[self.staff_member.pk],
        )

        response = self.client.get(update_url)

        self.assertEqual(response.status_code, 403)

        response = self.client.post(
            update_url,
            {"first_name": "Unauthorized"},
        )

        self.assertEqual(response.status_code, 403)

        self.staff_member.refresh_from_db()

        self.assertEqual(self.staff_member.first_name, "Grace")

    def test_staff_profile_routes_reject_non_staff_self_access(self):
        student_account = User.objects.create_student(
            date_of_birth=date(2003, 4, 8),
        )

        student_account.is_claimed = True
        student_account.save(update_fields=["is_claimed"])

        self.client.force_login(student_account)

        response = self.client.get(
            reverse("profiles:staff-self"),
        )
        self.assertEqual(response.status_code, 403)

        response = self.client.get(
            self.staff_detail_url(self.staff_member),
        )
        self.assertEqual(response.status_code, 403)

        self.client.force_login(self.admin)

        response = self.client.get(
            reverse("profiles:staff-self"),
        )
        self.assertEqual(response.status_code, 403)

    def test_staff_account_without_profile_receives_404(self):
        account = User.objects.create_staff(
            date_of_birth=date(1990, 1, 1),
        )

        account.is_claimed = True
        account.save(update_fields=["is_claimed"])

        self.client.force_login(account)

        response = self.client.get(
            reverse("profiles:staff-self"),
        )

        self.assertEqual(response.status_code, 404)

    def test_staff_profile_navigation_targets_exist(self):
        self.client.force_login(self.admin)

        response = self.client.get(
            self.staff_detail_url(self.staff_member),
        )

        sections = (
            "personal-information",
            "contact-information",
            "building-responsibility",
            "account-information",
        )

        for section in sections:
            with self.subTest(section=section):
                self.assertContains(
                    response,
                    f'id="{section}"',
                    count=1,
                )
                self.assertContains(
                    response,
                    f'href="#{section}"',
                )

        self.assertContains(response, "dms-profile-layout")
        self.assertContains(response, "dms-profile-navigation")

    def test_staff_profile_does_not_expose_credentials(self):
        account = self.staff_member.user
        password = "StaffProfileTestPassword123!"

        account.set_password(password)
        account.save(update_fields=["password"])

        self.client.force_login(self.admin)

        response = self.client.get(
            self.staff_detail_url(self.staff_member),
        )

        self.assertContains(
            response,
            "Account sign-in prerequisites are satisfied.",
        )
        self.assertNotContains(response, password)
        self.assertNotContains(response, account.password)

    def test_staff_detail_loads_relationships_in_one_query(self):
        request = RequestFactory().get(
            self.staff_detail_url(self.staff_member),
        )
        request.user = self.admin

        view = StaffDetailView()
        view.setup(request, pk=self.staff_member.pk)

        with self.assertNumQueries(1):
            staff_member = view.get_object()

            _ = staff_member.user.email
            _ = staff_member.gender.name
            _ = staff_member.building.name
            _ = staff_member.building.campus.name
            _ = staff_member.building.campus.university.name

        self.assertEqual(staff_member.pk, self.staff_member.pk)

    # ---------------------------------------------------------
    # STAFF PROFILE EDITING
    # ---------------------------------------------------------

    def staff_update_url(self, staff_member):
        return reverse(
            "profiles:staff-update",
            args=[staff_member.pk],
        )

    def staff_update_data(self, **overrides):
        """Return valid institutional identity correction data."""

        return {
            "first_name": "Grace",
            "middle_name": "",
            "last_name": "Mensah",
            "gender": self.gender.pk,
            **overrides,
        }

    def test_admin_receives_staff_identity_correction_form(self):
        self.client.force_login(self.admin)

        response = self.client.get(
            self.staff_update_url(self.staff_member),
        )

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "profiles/staff/edit.html")

        self.assertEqual(
            set(response.context["form"].fields),
            {"first_name", "middle_name", "last_name", "gender"},
        )

    def test_admin_can_correct_staff_identity(self):
        self.client.force_login(self.admin)

        female_gender, _ = Gender.objects.get_or_create(
            code="F",
            defaults={"name": "Female"},
        )

        response = self.client.post(
            self.staff_update_url(self.staff_member),
            self.staff_update_data(
                first_name="  Amelia  ",
                middle_name="Grace",
                last_name="Johnson",
                gender=female_gender.pk,
            ),
            follow=True,
        )

        self.assertRedirects(
            response,
            self.staff_detail_url(self.staff_member),
        )

        self.staff_member.refresh_from_db()

        self.assertEqual(
            self.staff_member.full_name,
            "Amelia Grace Johnson",
        )
        self.assertEqual(self.staff_member.gender_id, female_gender.pk)

        self.assertContains(
            response,
            "Staff profile updated successfully.",
        )

    def test_forged_protected_fields_are_not_persisted(self):
        """Extra POST fields must not modify operational authority."""

        original_user_id = self.staff_member.user_id
        original_staff_id = self.staff_member.staff_id

        self.client.force_login(self.admin)

        response = self.client.post(
            self.staff_update_url(self.staff_member),
            self.staff_update_data(
                first_name="Corrected",
                staff_id="FORGED001",
                user=str(self.other_manager.user_id),
                building=self.other_building.pk,
                role=Staff.Role.BUILDING_MANAGER,
                status=Staff.Status.SUSPENDED,
                accountStatus=User.AccountStatus.LOCKED,
                email="forged@example.com",
            ),
        )

        self.assertRedirects(
            response,
            self.staff_detail_url(self.staff_member),
        )

        self.staff_member.refresh_from_db()
        self.staff_member.user.refresh_from_db()

        self.assertEqual(self.staff_member.first_name, "Corrected")
        self.assertEqual(self.staff_member.user_id, original_user_id)
        self.assertEqual(self.staff_member.staff_id, original_staff_id)

        self.assertEqual(
            self.staff_member.building_id,
            self.building.pk,
        )
        self.assertEqual(
            self.staff_member.role,
            Staff.Role.BUILDING_STAFF,
        )
        self.assertEqual(
            self.staff_member.status,
            Staff.Status.ACTIVE,
        )
        self.assertEqual(
            self.staff_member.user.accountStatus,
            User.AccountStatus.ACTIVE,
        )
        self.assertEqual(
            self.staff_member.user.email,
            "grace@example.com",
        )
        
    def test_manager_can_correct_ordinary_staff_in_own_building(self):
        self.client.force_login(self.manager.user)

        response = self.client.post(
            self.staff_update_url(self.staff_member),
            self.staff_update_data(first_name="Corrected"),
        )

        self.assertRedirects(
            response,
            self.staff_detail_url(self.staff_member),
        )

        self.staff_member.refresh_from_db()
        self.assertEqual(self.staff_member.first_name, "Corrected")

    def test_manager_cannot_correct_manager_identities(self):
        """Manager identities require global administrator authority."""

        former_manager = self.create_staff(
            staff_id="STF0005",
            first_name="Former",
            last_name="Manager",
            building=self.building,
            role=Staff.Role.BUILDING_MANAGER,
            status=Staff.Status.INACTIVE,
            account_status=User.AccountStatus.LOCKED,
        )

        self.client.force_login(self.manager.user)

        for target in (self.manager, former_manager):
            with self.subTest(target=target.staff_id):
                update_url = self.staff_update_url(target)

                response = self.client.get(update_url)
                self.assertEqual(response.status_code, 403)

                response = self.client.post(
                    update_url,
                    self.staff_update_data(first_name="Unauthorized"),
                )
                self.assertEqual(response.status_code, 403)

                # Direct service calls must enforce the same restriction.
                with patch.object(
                    StaffService,
                    "_lock_staff",
                ) as lock:
                    with self.assertRaises(PermissionDenied):
                        StaffService.update_staff(
                            actor=self.manager.user,
                            staff=target,
                            first_name="Unauthorized",
                            middle_name="",
                            last_name="Manager",
                            gender=self.gender,
                        )

                    lock.assert_not_called()

    def test_manager_cannot_correct_staff_from_another_building(self):
        self.client.force_login(self.manager.user)

        update_url = self.staff_update_url(self.inactive_staff)

        response = self.client.get(update_url)
        self.assertEqual(response.status_code, 404)

        response = self.client.post(
            update_url,
            self.staff_update_data(first_name="Unauthorized"),
        )

        self.assertEqual(response.status_code, 404)

        self.inactive_staff.refresh_from_db()
        self.assertEqual(self.inactive_staff.first_name, "Peter")

    def test_staff_update_rechecks_target_building_after_locking(self):
        """
        A stale profile must not preserve access after a transfer.

        The service receives an earlier instance representing staff
        assigned to the manager's building, while the database
        contains a different building assignment.
        """

        stale_staff = self.staff_member

        Staff.objects.filter(pk=stale_staff.pk).update(
            building_id=self.other_building.pk,
        )

        with self.assertRaises(PermissionDenied):
            StaffService.update_staff(
                actor=self.manager.user,
                staff=stale_staff,
                first_name="Unauthorized",
                middle_name="",
                last_name="Mensah",
                gender=self.gender,
            )

        stale_staff.refresh_from_db()

        self.assertEqual(stale_staff.first_name, "Grace")
        self.assertEqual(
            stale_staff.building_id,
            self.other_building.pk,
        )

    def test_invalid_staff_update_preserves_existing_identity(self):
        self.client.force_login(self.admin)

        response = self.client.post(
            self.staff_update_url(self.staff_member),
            self.staff_update_data(
                first_name="",
                last_name="X" * 51,
            ),
        )

        self.assertEqual(response.status_code, 200)

        form = response.context["form"]

        self.assertIn("first_name", form.errors)
        self.assertIn("last_name", form.errors)

        self.staff_member.refresh_from_db()

        self.assertEqual(self.staff_member.first_name, "Grace")
        self.assertEqual(self.staff_member.last_name, "Mensah")

    def test_staff_update_requires_csrf_token(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.admin)

        update_url = self.staff_update_url(self.staff_member)

        response = client.post(
            update_url,
            self.staff_update_data(first_name="Unauthorized"),
        )

        self.assertEqual(response.status_code, 403)

        self.staff_member.refresh_from_db()
        self.assertEqual(self.staff_member.first_name, "Grace")

    def test_staff_edit_icons_respect_identity_correction_policy(self):
        self.client.force_login(self.admin)

        response = self.client.get(self.list_url)

        for target in (self.manager, self.staff_member):
            self.assertContains(
                response,
                f'aria-label="Edit profile for {target.full_name}"',
            )

        self.client.force_login(self.manager.user)

        response = self.client.get(self.list_url)

        self.assertContains(
            response,
            f'aria-label="Edit profile for {self.staff_member.full_name}"',
        )

        self.assertNotContains(
            response,
            f'aria-label="Edit profile for {self.manager.full_name}"',
        )

        response = self.client.get(
            self.staff_detail_url(self.manager),
        )

        self.assertFalse(response.context["can_edit_staff"])
        self.assertNotContains(
            response,
            'aria-label="Edit staff profile"',
        )
        
    # ---------------------------------------------------------
    # STAFF RESPONSIBILITY MANAGEMENT
    # ---------------------------------------------------------

    def staff_role_url(self, staff_member):
        return reverse(
            "profiles:staff-role",
            args=[staff_member.pk],
        )

    def staff_transfer_url(self, staff_member):
        return reverse(
            "profiles:staff-transfer",
            args=[staff_member.pk],
        )

    def responsibility_snapshot(self, staff_member):
        """Represent the state shown in an administrative confirmation."""

        return {
            "expected_role": staff_member.role,
            "expected_building_id": staff_member.building_id,
        }
        
    def test_admin_can_demote_and_appoint_building_manager(self):
        self.client.force_login(self.admin)

        response = self.client.post(
            self.staff_role_url(self.manager),
            {
                **self.responsibility_snapshot(self.manager),
                "role": Staff.Role.BUILDING_STAFF,
            },
        )

        self.assertRedirects(
            response,
            self.staff_detail_url(self.manager),
        )

        self.manager.refresh_from_db()

        self.assertEqual(
            self.manager.role,
            Staff.Role.BUILDING_STAFF,
        )

        response = self.client.post(
            self.staff_role_url(self.staff_member),
            {
                **self.responsibility_snapshot(self.staff_member),
                "role": Staff.Role.BUILDING_MANAGER,
            },
        )

        self.assertRedirects(
            response,
            self.staff_detail_url(self.staff_member),
        )

        self.staff_member.refresh_from_db()
        self.staff_member.user.refresh_from_db()

        self.assertEqual(
            self.staff_member.role,
            Staff.Role.BUILDING_MANAGER,
        )

        self.assertEqual(
            self.staff_member.user.accountStatus,
            User.AccountStatus.ACTIVE,
        )

        self.assertEqual(
            Staff.objects.for_building(self.building)
            .filter(
                role=Staff.Role.BUILDING_MANAGER,
                status=Staff.Status.ACTIVE,
            )
            .count(),
            1,
        )

    def test_second_active_manager_cannot_be_appointed(self):
        with self.assertRaises(ConflictError):
            StaffService.change_role(
                actor=self.admin,
                staff=self.staff_member,
                role=Staff.Role.BUILDING_MANAGER,
            )

        self.staff_member.refresh_from_db()

        self.assertEqual(
            self.staff_member.role,
            Staff.Role.BUILDING_STAFF,
        )

    def test_manager_cannot_grant_operational_roles(self):
        self.client.force_login(self.manager.user)

        response = self.client.post(
            self.staff_role_url(self.staff_member),
            {
                **self.responsibility_snapshot(self.staff_member),
                "role": Staff.Role.BUILDING_MANAGER,
            },
        )

        self.assertEqual(response.status_code, 403)

        with self.assertRaises(PermissionDenied):
            StaffService.change_role(
                actor=self.manager.user,
                staff=self.staff_member,
                role=Staff.Role.BUILDING_MANAGER,
            )

    def test_manager_cannot_create_another_manager_profile(self):
        user = User.objects.create_staff(
            date_of_birth=date(1990, 1, 1),
        )

        with self.assertRaises(PermissionDenied):
            StaffService.create_staff(
                actor=self.manager.user,
                user=user,
                staff_id="NEWSTF01",
                first_name="New",
                middle_name="",
                last_name="Manager",
                gender=self.gender,
                building=self.building,
                role=Staff.Role.BUILDING_MANAGER,
            )

        self.assertFalse(
            Staff.objects.filter(user=user).exists()
        ) 
    
    def test_admin_can_transfer_staff_without_changing_identity(self):
        self.client.force_login(self.admin)

        original_user_id = self.staff_member.user_id
        original_staff_id = self.staff_member.staff_id

        response = self.client.post(
            self.staff_transfer_url(self.staff_member),
            {
                **self.responsibility_snapshot(self.staff_member),
                "campus": self.other_building.campus_id,
                "building": self.other_building.pk,
            },
        )

        self.assertRedirects(
            response,
            self.staff_detail_url(self.staff_member),
        )

        self.staff_member.refresh_from_db()
        self.staff_member.user.refresh_from_db()

        self.assertEqual(
            self.staff_member.building_id,
            self.other_building.pk,
        )
        self.assertEqual(
            self.staff_member.role,
            Staff.Role.BUILDING_STAFF,
        )
        self.assertEqual(
            self.staff_member.status,
            Staff.Status.ACTIVE,
        )
        self.assertEqual(
            self.staff_member.user.accountStatus,
            User.AccountStatus.ACTIVE,
        )
        self.assertEqual(
            self.staff_member.user_id,
            original_user_id,
        )
        self.assertEqual(
            self.staff_member.staff_id,
            original_staff_id,
        )

    def test_manager_transfer_cannot_create_second_active_manager(self):
        with self.assertRaises(ConflictError):
            StaffService.transfer_staff(
                actor=self.admin,
                staff=self.manager,
                new_building=self.other_building,
            )

        self.manager.refresh_from_db()

        self.assertEqual(
            self.manager.building_id,
            self.building.pk,
        )
        self.assertEqual(
            self.manager.role,
            Staff.Role.BUILDING_MANAGER,
        )

    def test_transfer_rejects_inactive_destination_building(self):
        # Retain the earlier Building instance to ensure the service
        # does not trust its stale is_active value.
        Building.objects.filter(
            pk=self.other_building.pk,
        ).update(is_active=False)

        with self.assertRaises(ConflictError):
            StaffService.transfer_staff(
                actor=self.admin,
                staff=self.staff_member,
                new_building=self.other_building,
            )

        self.staff_member.refresh_from_db()

        self.assertEqual(
            self.staff_member.building_id,
            self.building.pk,
        )

    def test_inactive_building_allows_demotion_but_not_promotion(self):
        Building.objects.filter(
            pk=self.building.pk,
        ).update(is_active=False)

        StaffService.change_role(
            actor=self.admin,
            staff=self.manager,
            role=Staff.Role.BUILDING_STAFF,
        )

        with self.assertRaises(ConflictError):
            StaffService.change_role(
                actor=self.admin,
                staff=self.staff_member,
                role=Staff.Role.BUILDING_MANAGER,
            )

        self.manager.refresh_from_db()
        self.staff_member.refresh_from_db()

        self.assertEqual(
            self.manager.role,
            Staff.Role.BUILDING_STAFF,
        )
        self.assertEqual(
            self.staff_member.role,
            Staff.Role.BUILDING_STAFF,
        )  
        
    def test_stale_role_confirmation_is_rejected_after_transfer(self):
        self.client.force_login(self.admin)

        snapshot = self.responsibility_snapshot(self.staff_member)

        StaffService.transfer_staff(
            actor=self.admin,
            staff=self.staff_member,
            new_building=self.other_building,
        )

        response = self.client.post(
            self.staff_role_url(self.staff_member),
            {
                **snapshot,
                "role": Staff.Role.BUILDING_MANAGER,
            },
            follow=True,
        )

        self.assertContains(
            response,
            "The assigned building has changed",
        )

        self.staff_member.refresh_from_db()

        self.assertEqual(
            self.staff_member.building_id,
            self.other_building.pk,
        )
        self.assertEqual(
            self.staff_member.role,
            Staff.Role.BUILDING_STAFF,
        )

    def test_stale_transfer_confirmation_is_rejected_after_role_change(self):
        self.client.force_login(self.admin)

        snapshot = self.responsibility_snapshot(self.manager)

        StaffService.change_role(
            actor=self.admin,
            staff=self.manager,
            role=Staff.Role.BUILDING_STAFF,
        )

        response = self.client.post(
            self.staff_transfer_url(self.manager),
            {
                **snapshot,
                "campus": self.other_building.campus_id,
                "building": self.other_building.pk,
            },
            follow=True,
        )

        self.assertContains(
            response,
            "role has changed since you opened",
        )

        self.manager.refresh_from_db()

        self.assertEqual(
            self.manager.building_id,
            self.building.pk,
        )
        self.assertEqual(
            self.manager.role,
            Staff.Role.BUILDING_STAFF,
        )   
    
    def test_responsibility_modals_are_administrator_only(self):
        self.client.force_login(self.admin)

        response = self.client.get(
            self.staff_detail_url(self.staff_member),
        )

        self.assertTrue(
            response.context["can_manage_staff_responsibility"],
        )

        for modal_id in ("staffRoleModal", "staffTransferModal"):
            self.assertContains(
                response,
                f'id="{modal_id}"',
                count=1,
            )
            self.assertContains(
                response,
                f'data-bs-target="#{modal_id}"',
            )

        self.client.force_login(self.manager.user)

        response = self.client.get(
            self.staff_detail_url(self.staff_member),
        )

        self.assertFalse(
            response.context["can_manage_staff_responsibility"],
        )

        self.assertNotContains(response, 'id="staffRoleModal"')
        self.assertNotContains(response, 'id="staffTransferModal"')

    def test_responsibility_get_is_read_only_and_mutations_require_csrf(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.admin)

        operations = (
            (
                self.staff_role_url(self.staff_member), 405,
                {
                    **self.responsibility_snapshot(self.staff_member),
                    "role": Staff.Role.BUILDING_MANAGER,
                },
            ),
            (
                self.staff_transfer_url(self.staff_member), 200,
                {
                    **self.responsibility_snapshot(self.staff_member),
                    "campus": self.other_building.campus_id,
                    "building": self.other_building.pk,
                },
            ),
        )

        for url, get_status, data in operations:
            with self.subTest(url=url):

                response = client.get(url)
                self.assertEqual(response.status_code, get_status)
                if get_status == 200:
                    self.assertEqual(response.context["form"]["campus"].value(), self.building.campus_id)
                    self.assertIsNone(response.context["form"]["building"].value())

                response = client.post(url, data)
                self.assertEqual(response.status_code, 403)

        self.staff_member.refresh_from_db()

        self.assertEqual(
            self.staff_member.role,
            Staff.Role.BUILDING_STAFF,
        )
        self.assertEqual(
            self.staff_member.building_id,
            self.building.pk,
        )   
        
    # ---------------------------------------------------------
    # COORDINATED STAFF LIFECYCLE
    # ---------------------------------------------------------

    def staff_status_url(self, staff_member, action):
        return reverse(
            f"profiles:staff-{action}",
            args=[staff_member.pk],
        )

    def staff_status_data(self, staff_member):
        """Build the confirmation state from a persisted staff identity."""

        staff_member.refresh_from_db()

        snapshot = StaffStatusSnapshot.from_staff(
            staff_member,
            staff_member.user,
        )

        data = asdict(snapshot)

        data["expected_is_active"] = (
            "1" if snapshot.expected_is_active else "0"
        )

        return data

    def assert_staff_state(
        self,
        staff_member,
        *,
        profile_status,
        account_status,
        is_active,
    ):
        """Verify both records rather than only the returned instance."""

        staff_member.refresh_from_db()
        staff_member.user.refresh_from_db()

        self.assertEqual(staff_member.status, profile_status)

        self.assertEqual(
            staff_member.user.accountStatus,
            account_status,
        )

        self.assertEqual(
            staff_member.user.is_active,
            is_active,
        )
        

    def test_staff_lifecycle_transition_matrix(self):
        """Exercise all twelve state and operation combinations."""

        states = {
            Staff.Status.ACTIVE: (
                User.AccountStatus.ACTIVE,
                True,
            ),
            Staff.Status.INACTIVE: (
                User.AccountStatus.LOCKED,
                False,
            ),
            Staff.Status.SUSPENDED: (
                User.AccountStatus.SUSPENDED,
                False,
            ),
        }

        operations = {
            "activate": StaffService.activate_staff,
            "deactivate": StaffService.deactivate_staff,
            "suspend": StaffService.suspend_staff,
            "restore": StaffService.restore_staff,
        }

        allowed = {
            (Staff.Status.ACTIVE, "deactivate"): Staff.Status.INACTIVE,
            (Staff.Status.ACTIVE, "suspend"): Staff.Status.SUSPENDED,
            (Staff.Status.INACTIVE, "activate"): Staff.Status.ACTIVE,
            (Staff.Status.INACTIVE, "suspend"): Staff.Status.SUSPENDED,
            (Staff.Status.SUSPENDED, "restore"): Staff.Status.ACTIVE,
        }

        staff = self.staff_member

        for source, (account_status, is_active) in states.items():

            for action, operation in operations.items():

                with self.subTest(source=source, action=action):

                    # Establish an independent starting state
                    # for every transition being tested.
                    Staff.objects.filter(pk=staff.pk).update(
                        status=source,
                    )

                    User.objects.filter(pk=staff.user_id).update(
                        accountStatus=account_status,
                        is_active=is_active,
                    )

                    staff.refresh_from_db()

                    target = allowed.get((source, action))

                    if target is None:

                        with self.assertRaises(ConflictError):
                            operation(
                                actor=self.admin,
                                staff=staff,
                            )

                        target = source

                    else:
                        operation(
                            actor=self.admin,
                            staff=staff,
                        )

                    target_account, target_active = states[target]

                    self.assert_staff_state(
                        staff,
                        profile_status=target,
                        account_status=target_account,
                        is_active=target_active,
                    )

    def test_inconsistent_staff_states_cannot_bypass_suspension(self):

        User.objects.filter(
            pk=self.staff_member.user_id,
        ).update(
            accountStatus=User.AccountStatus.SUSPENDED,
            is_active=False,
        )

        for operation in (
            StaffService.activate_staff,
            StaffService.deactivate_staff,
            StaffService.suspend_staff,
            StaffService.restore_staff,
        ):
            with self.subTest(operation=operation.__name__):

                with self.assertRaises(ConflictError):
                    operation(
                        actor=self.admin,
                        staff=self.staff_member,
                    )

        self.assert_staff_state(
            self.staff_member,
            profile_status=Staff.Status.ACTIVE,
            account_status=User.AccountStatus.SUSPENDED,
            is_active=False,
        )

    def test_lifecycle_preserves_credentials_and_identity(self):

        staff = self.staff_member
        account = staff.user

        account.set_password("StaffLifecyclePassword123!")
        account.save(update_fields=["password"])

        original = (
            staff.staff_id,
            staff.user_id,
            staff.building_id,
            staff.role,
            account.password,
            account.is_claimed,
        )

        for operation in (
            StaffService.deactivate_staff,
            StaffService.activate_staff,
            StaffService.suspend_staff,
            StaffService.restore_staff,
        ):
            operation(actor=self.admin, staff=staff)

        staff.refresh_from_db()
        account.refresh_from_db()

        self.assertEqual(
            (
                staff.staff_id,
                staff.user_id,
                staff.building_id,
                staff.role,
                account.password,
                account.is_claimed,
            ),
            original,
        )


    def test_manager_can_manage_ordinary_staff_lifecycle(self):

        self.client.force_login(self.manager.user)

        staff = self.staff_member

        operations = (
            ("deactivate", Staff.Status.INACTIVE),
            ("activate", Staff.Status.ACTIVE),
            ("suspend", Staff.Status.SUSPENDED),
            ("restore", Staff.Status.ACTIVE),
        )

        for action, expected_status in operations:

            with self.subTest(action=action):

                response = self.client.post(
                    self.staff_status_url(staff, action),
                    self.staff_status_data(staff),
                )

                self.assertRedirects(
                    response,
                    self.staff_detail_url(staff),
                )

                staff.refresh_from_db()

                self.assertEqual(
                    staff.status,
                    expected_status,
                )

    def test_manager_cannot_change_manager_lifecycle(self):

        self.client.force_login(self.manager.user)

        for action in (
            "activate",
            "deactivate",
            "suspend",
            "restore",
        ):
            with self.subTest(action=action):

                response = self.client.post(
                    self.staff_status_url(self.manager, action),
                    self.staff_status_data(self.manager),
                )

                self.assertEqual(response.status_code, 403)

        self.assert_staff_state(
            self.manager,
            profile_status=Staff.Status.ACTIVE,
            account_status=User.AccountStatus.ACTIVE,
            is_active=True,
        )

    def test_manager_cannot_change_staff_in_another_building(self):

        self.client.force_login(self.manager.user)

        response = self.client.post(
            self.staff_status_url(self.other_manager, "suspend"),
            self.staff_status_data(self.other_manager),
        )

        self.assertEqual(response.status_code, 404)

        with self.assertRaises(PermissionDenied):
            StaffService.suspend_staff(
                actor=self.manager.user,
                staff=self.other_manager,
            )

    def test_restoration_cannot_create_second_active_manager(self):

        StaffService.suspend_staff(
            actor=self.admin,
            staff=self.manager,
        )

        StaffService.change_role(
            actor=self.admin,
            staff=self.staff_member,
            role=Staff.Role.BUILDING_MANAGER,
        )

        with self.assertRaises(ConflictError):
            StaffService.restore_staff(
                actor=self.admin,
                staff=self.manager,
            )

        self.assert_staff_state(
            self.manager,
            profile_status=Staff.Status.SUSPENDED,
            account_status=User.AccountStatus.SUSPENDED,
            is_active=False,
        )

    def test_inactive_building_prevents_staff_activation(self):

        StaffService.deactivate_staff(
            actor=self.admin,
            staff=self.staff_member,
        )

        Building.objects.filter(
            pk=self.building.pk,
        ).update(is_active=False)

        with self.assertRaises(ConflictError):
            StaffService.activate_staff(
                actor=self.admin,
                staff=self.staff_member,
            )

        self.assert_staff_state(
            self.staff_member,
            profile_status=Staff.Status.INACTIVE,
            account_status=User.AccountStatus.LOCKED,
            is_active=False,
        )

    def test_stale_staff_confirmation_cannot_remove_suspension(self):

        self.client.force_login(self.admin)

        staff = self.staff_member

        StaffService.deactivate_staff(
            actor=self.admin,
            staff=staff,
        )

        confirmation = self.staff_status_data(staff)

        StaffService.suspend_staff(
            actor=self.admin,
            staff=staff,
        )

        response = self.client.post(
            self.staff_status_url(staff, "activate"),
            confirmation,
            follow=True,
        )

        self.assertContains(
            response,
            "has changed since you opened the confirmation",
        )

        self.assert_staff_state(
            staff,
            profile_status=Staff.Status.SUSPENDED,
            account_status=User.AccountStatus.SUSPENDED,
            is_active=False,
        )

    def test_staff_lifecycle_rolls_back_if_account_write_fails(self):

        with patch.object(
            User,
            "save",
            side_effect=IntegrityError("Simulated account write failure"),
        ):
            with self.assertRaises(IntegrityError):
                StaffService.deactivate_staff(
                    actor=self.admin,
                    staff=self.staff_member,
                )

        self.assert_staff_state(
            self.staff_member,
            profile_status=Staff.Status.ACTIVE,
            account_status=User.AccountStatus.ACTIVE,
            is_active=True,
        )
        
    def test_staff_lifecycle_controls_real_authentication(self):

        staff = self.staff_member
        account = staff.user
        password = "StaffLifecyclePassword123!"

        account.set_password(password)
        account.is_claimed = True

        account.save(
            update_fields=["password", "is_claimed"],
        )

        backend = ProfileIdentifierBackend()

        login_url = reverse("accounts:login")

        credentials = {
            "identifier": staff.staff_id,
            "password": password,
        }

        self.assertIsNotNone(
            backend.authenticate(
                None,
                username=staff.staff_id,
                password=password,
            )
        )

        restrictions = (
            (
                StaffService.deactivate_staff,
                StaffService.activate_staff,
                "Your account is locked.",
            ),
            (
                StaffService.suspend_staff,
                StaffService.restore_staff,
                "Your account is suspended.",
            ),
        )

        for restrict, recover, expected_message in restrictions:

            with self.subTest(operation=restrict.__name__):

                restrict(
                    actor=self.admin,
                    staff=staff,
                )

                self.assertIsNone(
                    backend.get_user(staff.user_id)
                )

                response = self.client.post(
                    login_url,
                    credentials,
                )

                self.assertContains(
                    response,
                    expected_message,
                )

                self.assertNotIn(
                    SESSION_KEY,
                    self.client.session,
                )

                recover(
                    actor=self.admin,
                    staff=staff,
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
                    str(staff.user_id),
                )

                self.client.post(
                    reverse("accounts:logout"),
                )

    def test_staff_status_modals_match_current_lifecycle_state(self):

        self.client.force_login(self.admin)

        staff = self.staff_member

        cases = (
            (None, {"deactivate", "suspend"}),
            (
                StaffService.deactivate_staff,
                {"activate", "suspend"},
            ),
            (
                StaffService.suspend_staff,
                {"restore"},
            ),
        )

        for operation, expected_actions in cases:

            if operation is not None:
                operation(actor=self.admin, staff=staff)

            response = self.client.get(
                self.staff_detail_url(staff),
            )

            actions = response.context["staff_status_actions"]

            self.assertEqual(
                {action["key"] for action in actions},
                expected_actions,
            )

            for action in actions:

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

    def test_ordinary_staff_cannot_access_lifecycle_controls(self):

        self.client.force_login(self.staff_member.user)

        response = self.client.get(
            self.staff_detail_url(self.staff_member),
        )

        self.assertFalse(
            response.context["can_manage_staff_status"],
        )

        self.assertNotContains(
            response,
            'id="staff-status-management"',
        )

        response = self.client.post(
            self.staff_status_url(self.staff_member, "deactivate"),
            self.staff_status_data(self.staff_member),
        )

        self.assertEqual(response.status_code, 403)

    def test_staff_lifecycle_requires_post_csrf_and_confirmation(self):

        client = Client(enforce_csrf_checks=True)
        client.force_login(self.admin)

        staff = self.staff_member

        url = self.staff_status_url(staff, "deactivate")
        data = self.staff_status_data(staff)

        response = client.get(url)
        self.assertEqual(response.status_code, 405)

        response = client.post(url, data)
        self.assertEqual(response.status_code, 403)

        response = client.get(
            self.staff_detail_url(staff),
        )

        csrf_token = str(response.context["csrf_token"])

        # A CSRF token alone is insufficient. The lifecycle
        # confirmation snapshot must also be supplied.
        response = client.post(
            url,
            {"csrfmiddlewaretoken": csrf_token},
        )

        self.assertEqual(response.status_code, 302)

        self.assert_staff_state(
            staff,
            profile_status=Staff.Status.ACTIVE,
            account_status=User.AccountStatus.ACTIVE,
            is_active=True,
        )

        data["csrfmiddlewaretoken"] = csrf_token

        response = client.post(url, data)

        self.assertRedirects(
            response,
            self.staff_detail_url(staff),
        )

        self.assert_staff_state(
            staff,
            profile_status=Staff.Status.INACTIVE,
            account_status=User.AccountStatus.LOCKED,
            is_active=False,
        )

    # ---------------------------------------------------------
    # PROTECTED STAFF IDENTITY DELETION
    # ---------------------------------------------------------

    def staff_delete_url(self, staff):
        return reverse(
            "profiles:staff-delete",
            args=[staff.pk],
        )

    def delete_unused_staff(self, **overrides):
        """Remove the unused inactive fixture through the domain service."""

        staff = self.inactive_staff

        StaffService.delete_staff(
            actor=self.admin,
            staff=staff,
            confirmation_staff_id=overrides.get(
                "confirmation_staff_id",
                staff.staff_id,
            ),
        )

    def assert_staff_identity_exists(self, staff):
        """Verify that neither part of the identity was removed."""

        self.assertTrue(
            Staff.objects.filter(pk=staff.pk).exists()
        )

        self.assertTrue(
            User.objects.filter(pk=staff.user_id).exists()
        )
        
    def test_unused_staff_identity_can_be_deleted(self):

        staff_pk = self.inactive_staff.pk
        user_pk = self.inactive_staff.user_id

        self.delete_unused_staff()

        self.assertFalse(
            Staff.objects.filter(pk=staff_pk).exists()
        )

        self.assertFalse(
            User.objects.filter(pk=user_pk).exists()
        )

        self.assertTrue(
            User.objects.filter(pk=self.admin.pk).exists()
        )

        self.assertTrue(
            Building.objects.filter(
                pk=self.other_building.pk,
            ).exists()
        )

    def test_staff_deletion_rolls_back_if_account_deletion_fails(self):

        staff = self.inactive_staff

        with patch.object(
            User,
            "delete",
            side_effect=IntegrityError(
                "Simulated account deletion failure"
            ),
        ):
            with self.assertRaises(ConflictError):
                self.delete_unused_staff()

        self.assert_staff_identity_exists(staff)

    def test_direct_account_deletion_is_protected_by_staff_profile(self):

        staff = self.inactive_staff

        with self.assertRaises(ProtectedError):
            staff.user.delete()

        self.assert_staff_identity_exists(staff)

    def test_active_or_suspended_staff_cannot_be_deleted(self):

        staff = self.inactive_staff

        states = (
            (
                Staff.Status.ACTIVE,
                User.AccountStatus.ACTIVE,
                True,
            ),
            (
                Staff.Status.SUSPENDED,
                User.AccountStatus.SUSPENDED,
                False,
            ),
        )

        for profile_status, account_status, is_active in states:

            with self.subTest(profile_status=profile_status):

                Staff.objects.filter(pk=staff.pk).update(
                    status=profile_status,
                )

                User.objects.filter(pk=staff.user_id).update(
                    accountStatus=account_status,
                    is_active=is_active,
                )

                with self.assertRaises(ConflictError):
                    self.delete_unused_staff()

                self.assert_staff_identity_exists(staff)

    def test_claimed_staff_account_cannot_be_deleted(self):

        staff = self.inactive_staff

        User.objects.filter(pk=staff.user_id).update(
            is_claimed=True,
        )

        with self.assertRaises(ConflictError):
            self.delete_unused_staff()

        self.assert_staff_identity_exists(staff)

    def test_staff_with_sign_in_history_cannot_be_deleted(self):

        staff = self.inactive_staff

        User.objects.filter(pk=staff.user_id).update(
            last_login=timezone.now(),
        )

        with self.assertRaises(ConflictError):
            self.delete_unused_staff()

        self.assert_staff_identity_exists(staff)

    def test_staff_account_with_admin_privileges_cannot_be_deleted(self):

        staff = self.inactive_staff

        User.objects.filter(pk=staff.user_id).update(
            is_staff=True,
        )

        with self.assertRaises(ConflictError):
            self.delete_unused_staff()

        self.assert_staff_identity_exists(staff)

    def test_incorrect_staff_id_prevents_deletion(self):

        with self.assertRaises(ValidationError):
            self.delete_unused_staff(
                confirmation_staff_id="WRONG-ID",
            )

        self.assert_staff_identity_exists(
            self.inactive_staff,
        )    
        
    def create_staff_allocation_reference(self, staff):
        """Create a persisted allocation referencing the staff account."""

        return AllocationRequest.objects.create(
            request_type=AllocationRequest.RequestType.INDIVIDUAL,
            source=AllocationRequest.Source.ADMINISTRATIVE,
            allocation_strategy=(
                AllocationRequest.AllocationStrategy.AUTOMATIC
            ),
            status=AllocationRequest.Status.PENDING,
            building=staff.building,
            requested_by=staff.user,
        )

    def test_allocation_history_prevents_staff_deletion(self):

        staff = self.inactive_staff

        allocation = self.create_staff_allocation_reference(
            staff,
        )

        with self.assertRaises(ConflictError) as error:
            self.delete_unused_staff()

        self.assertIn(
            "related records",
            str(error.exception),
        )

        allocation.refresh_from_db()

        # The historical actor attribution must remain intact.
        self.assertEqual(
            allocation.requested_by_id,
            staff.user_id,
        )

        self.assert_staff_identity_exists(staff)

    def test_administrative_audit_history_prevents_staff_deletion(self):

        staff = self.inactive_staff

        for target in (staff, staff.user):

            with self.subTest(model=target._meta.model_name):

                entry = LogEntry.objects.create(
                    user=self.admin,
                    content_type=ContentType.objects.get_for_model(
                        target,
                    ),
                    object_id=str(target.pk),
                    object_repr=str(target),
                    action_flag=ADDITION,
                )

                with self.assertRaises(ConflictError):
                    self.delete_unused_staff()

                self.assert_staff_identity_exists(staff)

                self.assertTrue(
                    LogEntry.objects.filter(pk=entry.pk).exists()
                )

                # Isolate the next target-history check.
                entry.delete()
                
    def test_only_global_administrators_can_delete_staff(self):

        staff = self.inactive_staff

        for actor in (
            self.other_manager.user,
            self.staff_member.user,
        ):
            with self.subTest(actor=actor.pk):

                with self.assertRaises(PermissionDenied):
                    StaffService.delete_staff(
                        actor=actor,
                        staff=staff,
                        confirmation_staff_id=staff.staff_id,
                    )

                self.client.force_login(actor)

                response = self.client.post(
                    self.staff_delete_url(staff),
                    {
                        "confirmation_staff_id": staff.staff_id,
                    },
                )

                self.assertEqual(response.status_code, 403)

        self.assert_staff_identity_exists(staff)

    def test_unused_staff_profile_displays_deletion_confirmation(self):

        self.client.force_login(self.admin)

        response = self.client.get(
            self.staff_detail_url(self.inactive_staff),
        )

        self.assertTrue(response.context["can_delete_staff"])

        self.assertEqual(
            response.context["deletion_blockers"],
            [],
        )

        self.assertContains(
            response,
            'id="staffDeleteModal"',
            count=1,
        )

        self.assertContains(
            response,
            'data-bs-target="#staffDeleteModal"',
        )

        self.assertContains(
            response,
            'name="confirmation_staff_id"',
        )

    def test_protected_staff_profile_displays_only_restrictions(self):

        self.client.force_login(self.admin)

        response = self.client.get(
            self.staff_detail_url(self.staff_member),
        )

        self.assertTrue(response.context["can_delete_staff"])

        self.assertTrue(response.context["deletion_blockers"])

        self.assertContains(response, "Protected identity")

        self.assertNotContains(
            response,
            'name="confirmation_staff_id"',
        )

    def test_manager_does_not_receive_staff_deletion_controls(self):

        self.client.force_login(self.other_manager.user)

        response = self.client.get(
            self.staff_detail_url(self.inactive_staff),
        )

        self.assertFalse(response.context["can_delete_staff"])

        self.assertNotContains(
            response,
            'id="identity-removal"',
        )

        self.assertNotContains(
            response,
            'id="staffDeleteModal"',
        )  
        
    def test_stale_deletion_confirmation_rechecks_dependencies(self):

        staff = self.inactive_staff

        self.client.force_login(self.admin)

        response = self.client.get(
            self.staff_detail_url(staff),
        )

        self.assertEqual(
            response.context["deletion_blockers"],
            [],
        )

        # A dependency appears after the confirmation was rendered.
        allocation = self.create_staff_allocation_reference(staff)

        response = self.client.post(
            self.staff_delete_url(staff),
            {"confirmation_staff_id": staff.staff_id},
            follow=True,
        )

        self.assertContains(response, "related records")

        allocation.refresh_from_db()

        self.assertEqual(
            allocation.requested_by_id,
            staff.user_id,
        )

        self.assert_staff_identity_exists(staff)

    def test_staff_deletion_requires_post_csrf_and_confirmation(self):

        staff = self.inactive_staff

        staff_pk = staff.pk
        user_pk = staff.user_id

        client = Client(enforce_csrf_checks=True)

        client.force_login(self.admin)

        url = self.staff_delete_url(staff)

        response = client.get(url)

        self.assertEqual(response.status_code, 405)

        response = client.post(
            url,
            {"confirmation_staff_id": staff.staff_id},
        )

        self.assertEqual(response.status_code, 403)

        response = client.get(
            self.staff_detail_url(staff),
        )

        csrf_token = str(response.context["csrf_token"])

        # An empty confirmation must not delete either record.
        response = client.post(
            url,
            {"csrfmiddlewaretoken": csrf_token},
        )

        self.assertEqual(response.status_code, 302)

        self.assert_staff_identity_exists(staff)

        # A valid confirmation can complete the protected deletion.
        response = client.post(
            url,
            {
                "csrfmiddlewaretoken": csrf_token,
                "confirmation_staff_id": staff.staff_id,
            },
        )

        self.assertRedirects(
            response,
            self.list_url,
        )

        self.assertFalse(
            Staff.objects.filter(pk=staff_pk).exists()
        )

        self.assertFalse(
            User.objects.filter(pk=user_pk).exists()
        )
