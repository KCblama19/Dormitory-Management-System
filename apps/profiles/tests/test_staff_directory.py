
"""Integration and query-performance tests for the staff directory."""

from datetime import date
from unittest.mock import patch

from django.test import RequestFactory, TestCase
from django.urls import reverse

from apps.accounts.models import User
from apps.accommodations.models import BedConfiguration, Building, Campus
from apps.core.models.gender_model import Gender
from apps.profiles.staff.models.staff_models import Staff
from apps.profiles.views.staff.staff_views import StaffListView
from apps.university.models import University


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
