from unittest.mock import Mock, patch

from django.contrib.auth.models import AnonymousUser
from django.contrib.messages.storage.cookie import CookieStorage
from django.core.exceptions import PermissionDenied as HttpPermissionDenied
from django.test import RequestFactory, SimpleTestCase, TestCase, override_settings
from django.urls import include, path, resolve, reverse

from apps.accounts.models import User
from apps.accommodations.models import Building
from apps.core.exceptions import ConflictError, PermissionDenied, ValidationError
from apps.core.models.gender_model import Gender
from apps.profiles.staff.forms.staff_forms import CreateStaffForm, StaffDetailsForm
from apps.profiles.staff.models.staff_models import Staff

from apps.profiles.staff.services.staff_service import (
    StaffService,
    StaffStatusSnapshot,
)

from apps.profiles.views.staff.staff_views import StaffListView, StaffStatusView

urlpatterns = [path("profiles/", include("apps.profiles.urls"))]


def account(account_type: User.AccountType) -> User:
    """Create an unsaved account with the attributes used by the policies."""
    return User(
        account_type=account_type,
        accountStatus=User.AccountStatus.ACTIVE,
        is_active=True,
    )


def staff_account(building: Building, role: Staff.Role) -> User:
    """Attach an in-memory profile so policy checks can use its building and role."""
    user = account(User.AccountType.STAFF)
    user.staff_profile = Staff(building=building, role=role, status=Staff.Status.ACTIVE)
    return user


@override_settings(ROOT_URLCONF=__name__, LOGIN_URL="/accounts/login/")
class StaffViewTests(SimpleTestCase):
    def setUp(self) -> None:
        self.factory = RequestFactory()
        self.building = Building(pk=1)

    def test_anonymous_directory_redirects_to_login(self) -> None:
        url = reverse("profiles:staff-list")
        request = self.factory.get(url)
        request.user = AnonymousUser()

        response = resolve(url).func(request)

        self.assertRedirects(
            response,
            f"/accounts/login/?next={url}",
            fetch_redirect_response=False,
        )

    def test_building_staff_cannot_browse_the_directory(self) -> None:
        url = reverse("profiles:staff-list")
        request = self.factory.get(url)
        request.user = staff_account(self.building, Staff.Role.BUILDING_STAFF)

        with self.assertRaises(HttpPermissionDenied):
            resolve(url).func(request)

    def test_manager_directory_is_limited_to_their_building(self) -> None:
        request = self.factory.get(reverse("profiles:staff-list"))
        request.user = staff_account(self.building, Staff.Role.BUILDING_MANAGER)
        view = StaffListView()
        view.setup(request)

        with patch.object(Staff.objects, "select_related") as select_related:
            view.get_queryset()

        select_related.return_value.for_building.assert_called_once_with(self.building.pk)

    def test_activation_requires_post(self) -> None:
        url = reverse("profiles:staff-activate", args=[1])
        request = self.factory.get(url)
        request.user = account(User.AccountType.ADMIN)

        response = resolve(url).func(request, pk=1)

        self.assertEqual(response.status_code, 405)

    def test_activation_post_passes_actor_and_target_to_service(self):

        url = reverse("profiles:staff-activate", args=[1])

        request = self.factory.post(
            url,
            {
                "expected_profile_status": Staff.Status.INACTIVE,
                "expected_account_status": User.AccountStatus.LOCKED,
                "expected_is_active": "0",
                "expected_role": Staff.Role.BUILDING_STAFF,
                "expected_building_id": 1,
            },
        )

        request.user = account(User.AccountType.ADMIN)
        request._messages = CookieStorage(request)

        staff = Staff(pk=1)
        activate = Mock(return_value=staff)

        with (
            patch(
                "apps.profiles.views.staff.staff_views.get_object_or_404",
                return_value=staff,
            ),
            patch.dict(
                StaffStatusView.operations,
                {"activate": (activate, "Activated.")},
            ),
        ):
            response = resolve(url).func(request, pk=1)

        activate.assert_called_once_with(
            actor=request.user,
            staff=staff,
            expected_state=StaffStatusSnapshot(
                expected_profile_status=Staff.Status.INACTIVE,
                expected_account_status=User.AccountStatus.LOCKED,
                expected_is_active=False,
                expected_role=Staff.Role.BUILDING_STAFF,
                expected_building_id=1,
            ),
        )

        self.assertRedirects(
            response,
            reverse("profiles:staff-detail", args=[1]),
            fetch_redirect_response=False,
        )
        
    def test_create_has_profile_fields_and_details_form_has_no_placement_fields(self) -> None:
        fields = {"first_name", "middle_name", "last_name", "gender"}

        self.assertTrue(fields.issubset(CreateStaffForm.base_fields))
        self.assertEqual(set(StaffDetailsForm.base_fields), fields)


class StaffServiceTests(TestCase):
    
    def setUp(self) -> None:
        self.admin = User.objects.create_superuser(
            email="staff-service@example.test", password="FictionalStaffFixture!",
        )
        self.source = Building(pk=1)
        self.destination = Building(pk=2)
        self.staff_user = account(User.AccountType.STAFF)
        self.staff = Staff(pk=10, user=self.staff_user, building=self.source)

    def test_manager_cannot_transfer_a_staff_member_out_of_their_building(self) -> None:
        manager = staff_account(self.source, Staff.Role.BUILDING_MANAGER)

        with (
            patch.object(StaffService, "_lock_staff", return_value=self.staff),
            patch.object(StaffService, "_save") as save,
        ):
            with self.assertRaises(PermissionDenied):
                StaffService.transfer_staff(
                    actor=manager, staff=self.staff, new_building=self.destination
                )

        save.assert_not_called()

    def test_manager_cannot_assign_staff_from_another_building_to_their_own(self) -> None:
        manager = staff_account(self.destination, Staff.Role.BUILDING_MANAGER)

        with (
            patch.object(StaffService, "_lock_staff", return_value=self.staff),
            patch.object(StaffService, "_save") as save,
        ):
            with self.assertRaises(PermissionDenied):
                StaffService.assign_staff_to_building(
                    actor=manager, staff=self.staff, building=self.destination
                )

        save.assert_not_called()

    def test_admin_transfer_preserves_inactive_profile_and_locked_account(self) -> None:
        self.staff.status = Staff.Status.INACTIVE
        self.staff_user.accountStatus = User.AccountStatus.LOCKED
        self.staff_user.is_active = False

        with (
            patch.object(StaffService, "_lock_staff", return_value=self.staff),
            patch.object(StaffService, "_save", return_value=self.staff) as save,
            patch.object(
                StaffService,
                "_get_active_building",
                return_value=self.destination,
            ),
        ):
            result = StaffService.transfer_staff(
                actor=self.admin, staff=self.staff, new_building=self.destination
            )

        self.assertEqual(result.building_id, self.destination.pk)
        self.assertEqual(result.status, Staff.Status.INACTIVE)
        self.assertEqual(result.user.accountStatus, User.AccountStatus.LOCKED)
        self.assertFalse(result.user.is_active)
        save.assert_called_once_with(self.staff, ("building", "role"))

    def test_deactivate_uses_staff_and_account_choice_values(self) -> None:
        with (
            patch.object(StaffService, "_lock_staff", return_value=self.staff),
            patch.object(StaffService, "_lock_staff_account", return_value=self.staff_user),
            patch.object(StaffService, "_save", return_value=self.staff) as save_staff,
            patch.object(self.staff_user, "save") as save_user,
        ):
            result = StaffService.deactivate_staff(actor=self.admin, staff=self.staff)

        self.assertEqual(result.status, Staff.Status.INACTIVE)
        self.assertEqual(result.user.accountStatus, User.AccountStatus.LOCKED)
        self.assertFalse(result.user.is_active)
        self.assertEqual(result.user.session_version, 1)
        save_staff.assert_called_once_with(self.staff, ("status",))
        save_user.assert_called_once_with(update_fields=("accountStatus", "is_active", "session_version"))

    def test_creation_stores_identifier_on_staff_profile(self) -> None:
        """Institutional staff identifiers belong to the Staff profile."""

        with (
            patch.object(
                StaffService,
                "_lock_staff_account",
                return_value=self.staff_user,
            ),
            patch.object(
                StaffService,
                "_check_duplicate_profile",
            ) as check_duplicate,
            patch.object(
                StaffService,
                "_save",
                side_effect=lambda staff: staff,
            ) as save,
            patch.object(
                StaffService,
                "_get_active_building",
                return_value=self.source,
            ),
        ):
            result = StaffService.create_staff(
                actor=self.admin,
                user=self.staff_user,
                staff_id=" STAFF18 ",
                first_name="Test",
                middle_name="Staff",
                last_name="Profile",
                gender=Gender(),
                building=self.source,
            )

        self.assertEqual(result.staff_id, "STAFF18")
        self.assertEqual(result.user, self.staff_user)
        self.assertEqual(result.building, self.source)

        self.assertEqual(check_duplicate.call_count, 2)

        check_duplicate.assert_called_with(
            self.staff_user,
            "STAFF18",
        )

        save.assert_called_once_with(result)
        
        
    def test_manager_slot_uses_profile_status(self) -> None:
        self.staff.role = Staff.Role.BUILDING_MANAGER
        self.staff.status = Staff.Status.ACTIVE

        with patch.object(Staff.objects, "for_building") as for_building:
            managers = for_building.return_value.managers.return_value
            managers.filter.return_value.exclude.return_value.exists.return_value = True

            with self.assertRaises(ConflictError):
                StaffService._save(self.staff)

        for_building.assert_called_once_with(self.source.pk)
        managers.filter.assert_called_once_with(status=Staff.Status.ACTIVE)

    def test_unauthorized_staff_operations_do_not_acquire_profile_lock(self):
        """Reject actors without management authority before locking."""

        ordinary_staff = staff_account(
            self.source,
            Staff.Role.BUILDING_STAFF,
        )

        inactive_manager = staff_account(
            self.source,
            Staff.Role.BUILDING_MANAGER,
        )
        inactive_manager.staff_profile.status = Staff.Status.INACTIVE

        locked_admin = account(User.AccountType.ADMIN)
        locked_admin.accountStatus = User.AccountStatus.LOCKED
        locked_admin.is_active = False

        actors = (
            account(User.AccountType.STUDENT),
            ordinary_staff,
            inactive_manager,
            locked_admin,
            AnonymousUser(),
        )

        operations = (
            (
                StaffService.update_staff,
                {
                    "first_name": "Test",
                    "middle_name": "",
                    "last_name": "Staff",
                    "gender": Gender(),
                },
            ),
            (
                StaffService.assign_staff_to_building,
                {"building": self.source},
            ),
            (
                StaffService.transfer_staff,
                {"new_building": self.destination},
            ),
            (
                StaffService.change_role,
                {"role": Staff.Role.BUILDING_MANAGER},
            ),
            (StaffService.activate_staff, {}),
            (StaffService.deactivate_staff, {}),
        )

        for actor in actors:
            for operation, kwargs in operations:

                with self.subTest(
                    actor=getattr(actor, "account_type", "anonymous"),
                    operation=operation.__name__,
                ):
                    with patch.object(
                        StaffService,
                        "_lock_staff",
                    ) as lock:

                        with self.assertRaises(PermissionDenied):
                            operation(
                                actor=actor,
                                staff=self.staff,
                                **kwargs,
                            )

                        lock.assert_not_called()

    def test_management_lock_does_not_replace_target_authorization(self):
        """Fresh management authority does not override building scope."""

        manager = staff_account(
            self.destination,
            Staff.Role.BUILDING_MANAGER,
        )

        with (
            patch.object(
                StaffService,
                "_lock_management_context",
                return_value=(manager, self.staff),
            ) as lock_context,
            patch.object(
                StaffService,
                "_set_status",
            ) as set_status,
        ):
            with self.assertRaises(PermissionDenied):
                StaffService.deactivate_staff(
                    actor=manager,
                    staff=self.staff,
                )

        lock_context.assert_called_once_with(
            actor=manager,
            staff=self.staff,
        )

        set_status.assert_not_called()
