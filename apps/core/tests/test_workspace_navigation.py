"""
Regression tests for workspace navigation presentation.

I verify that the workspace reflects the existing policy
rules without granting operational navigation based solely
on an account's institutional type.
"""

from types import SimpleNamespace

from django.test import RequestFactory, SimpleTestCase
from django.urls import resolve, reverse

from apps.core.templatetags.workspace_tags import (
    get_workspace_navigation,
)


class WorkspaceNavigationTests(SimpleTestCase):
    """Verify role-aware workspace navigation."""

    def setUp(self) -> None:
        self.factory = RequestFactory()

    def make_actor(
        self,
        account_type: str,
        *,
        account_status: str = "ACTIVE",
        staff_profile=None,
    ) -> SimpleNamespace:
        """
        Create a lightweight actor containing the attributes
        required by the existing authorization policies.

        I avoid database records because these tests concern
        navigation presentation rather than model persistence.
        """
        return SimpleNamespace(
            is_authenticated=True,
            is_active=True,
            account_type=account_type,
            accountStatus=account_status,
            staff_profile=staff_profile,
        )

    def get_navigation(
        self,
        actor,
        view_name: str = "accounts:dashboard",
    ) -> dict:
        """Prepare navigation context for a named application route."""
        request = self.factory.get(reverse(view_name))
        request.user = actor
        request.resolver_match = resolve(request.path)

        return get_workspace_navigation({"request": request})

    def test_global_admin_has_academic_navigation(self) -> None:
        """An active global administrator can see academic navigation."""
        actor = self.make_actor("ADMIN")

        navigation = self.get_navigation(actor)

        self.assertEqual(
            navigation["role_label"],
            "Global administrator",
        )
        self.assertTrue(navigation["show_academic_years"])

    def test_building_manager_has_correct_workspace(self) -> None:
        """A building manager receives their assigned building context."""
        building = SimpleNamespace(pk=1)

        staff = SimpleNamespace(
            role="BUILDING_MANAGER",
            status="ACTIVE",
            building=building,
        )

        actor = self.make_actor("STAFF", staff_profile=staff)

        navigation = self.get_navigation(actor)

        self.assertEqual(
            navigation["role_label"],
            "Building manager",
        )
        self.assertIs(navigation["building"], building)
        self.assertFalse(navigation["show_academic_years"])

    def test_building_staff_has_correct_workspace(self) -> None:
        """Ordinary building staff are distinguished from managers."""
        staff = SimpleNamespace(
            role="BUILDING_STAFF",
            status="ACTIVE",
            building=SimpleNamespace(pk=1),
        )

        actor = self.make_actor("STAFF", staff_profile=staff)

        navigation = self.get_navigation(actor)

        self.assertEqual(
            navigation["role_label"],
            "Building staff",
        )
        self.assertFalse(navigation["show_academic_years"])

    def test_student_has_student_workspace(self) -> None:
        """Students do not receive institutional administration links."""
        actor = self.make_actor("STUDENT")
        actor.student = SimpleNamespace(pk=1)

        navigation = self.get_navigation(actor)

        self.assertEqual(navigation["role_label"], "Student")
        self.assertFalse(navigation["show_academic_years"])

    def test_student_without_profile_has_limited_workspace(self) -> None:
        actor = self.make_actor("STUDENT")

        navigation = self.get_navigation(actor)

        self.assertEqual(navigation["role_label"], "Limited workspace")
        self.assertFalse(navigation["show_my_profile"])
        self.assertEqual(navigation["accommodation"], [])

    def test_staff_without_profile_has_limited_workspace(self) -> None:
        """A staff account alone does not establish operational authority."""
        actor = self.make_actor("STAFF")

        navigation = self.get_navigation(actor)

        self.assertEqual(
            navigation["role_label"],
            "Limited workspace",
        )
        self.assertIsNone(navigation["building"])
        self.assertFalse(navigation["show_academic_years"])

    def test_inactive_staff_profile_has_limited_workspace(self) -> None:
        """Inactive staff profiles do not receive operational identity."""
        staff = SimpleNamespace(
            role="BUILDING_MANAGER",
            status="INACTIVE",
            building=SimpleNamespace(pk=1),
        )

        actor = self.make_actor("STAFF", staff_profile=staff)

        navigation = self.get_navigation(actor)

        self.assertEqual(
            navigation["role_label"],
            "Limited workspace",
        )

    def test_suspended_admin_has_limited_workspace(self) -> None:
        """An unusable admin account does not receive admin navigation."""
        actor = self.make_actor(
            "ADMIN",
            account_status="SUSPENDED",
        )

        navigation = self.get_navigation(actor)

        self.assertEqual(
            navigation["role_label"],
            "Limited workspace",
        )
        self.assertFalse(navigation["show_academic_years"])

    def test_academic_year_navigation_is_active(self) -> None:
        """The current academic directory is identified correctly."""
        actor = self.make_actor("ADMIN")

        navigation = self.get_navigation(
            actor,
            "profiles:academic-year-list",
        )

        self.assertTrue(navigation["academic_years_active"])
        self.assertTrue(navigation["academic_years_current"])
        self.assertFalse(navigation["is_overview"])
        
    def test_catalog_navigation_requires_global_admin(self):

        for role in ("ADMIN", "STAFF", "STUDENT"):

            navigation = self.get_navigation(
                self.make_actor(role),
            )

            for resource in (
                "degrees",
                "departments",
                "majors",
                "programs",
            ):
                with self.subTest(
                    role=role,
                    resource=resource,
                ):
                    self.assertEqual(
                        navigation[f"show_{resource}"],
                        role == "ADMIN",
                    )

    def test_catalog_navigation_identifies_current_resource(self):

        actor = self.make_actor("ADMIN")

        resources = (
            ("degrees", "profiles:degree-list"),
            ("departments", "profiles:department-list"),
            ("majors", "profiles:major-list"),
            ("programs", "profiles:program-list"),
        )

        for resource, view_name in resources:

            with self.subTest(resource=resource):

                navigation = self.get_navigation(
                    actor,
                    view_name,
                )

                self.assertTrue(
                    navigation[f"{resource}_active"]
                )

                self.assertTrue(
                    navigation[f"{resource}_current"]
                )

                for other_resource, _ in resources:
                    if other_resource != resource:
                        self.assertFalse(
                            navigation[
                                f"{other_resource}_active"
                            ]
                        )
                        
    def test_student_directory_navigation_requires_admin(self):

        for role in ("ADMIN", "STAFF", "STUDENT"):

            with self.subTest(role=role):

                navigation = self.get_navigation(
                    self.make_actor(role),
                )

                self.assertEqual(
                    navigation["show_students"],
                    role == "ADMIN",
                )

    def test_student_directory_navigation_is_current(self):

        navigation = self.get_navigation(
            self.make_actor("ADMIN"),
            "profiles:student-list",
        )

        self.assertTrue(navigation["students_active"])
        self.assertTrue(navigation["students_current"])
        self.assertFalse(navigation["is_overview"])
        
    def test_my_profile_requires_linked_student_identity(self):

        actor = self.make_actor("STUDENT")

        navigation = self.get_navigation(actor)

        self.assertFalse(
            navigation["show_my_profile"]
        )

        actor.student = SimpleNamespace(pk=1)

        navigation = self.get_navigation(actor)

        self.assertTrue(
            navigation["show_my_profile"]
        )

    def test_my_profile_navigation_is_unavailable_to_admin_and_staff(self):

        for role in ("ADMIN", "STAFF"):

            with self.subTest(role=role):

                navigation = self.get_navigation(
                    self.make_actor(role),
                )

                self.assertFalse(
                    navigation["show_my_profile"]
                ) 

    def test_staff_navigation_respects_management_authority(self):
        building = SimpleNamespace(pk=1)

        cases = (
            (self.make_actor("ADMIN"), True),
            (
                self.make_actor(
                    "STAFF",
                    staff_profile=SimpleNamespace(
                        role="BUILDING_MANAGER",
                        status="ACTIVE",
                        building=building,
                    ),
                ),
                True,
            ),
            (
                self.make_actor(
                    "STAFF",
                    staff_profile=SimpleNamespace(
                        role="BUILDING_STAFF",
                        status="ACTIVE",
                        building=building,
                    ),
                ),
                False,
            ),
            (self.make_actor("STUDENT"), False),
        )

        for actor, expected in cases:
            with self.subTest(account_type=actor.account_type):
                navigation = self.get_navigation(
                    actor,
                    "profiles:staff-list",
                )

                self.assertEqual(navigation["show_staff"], expected)
                self.assertTrue(navigation["staff_current"])
                self.assertTrue(navigation["staff_active"]) 

    def test_staff_self_profile_navigation_is_independent_of_directory(self):
        building = SimpleNamespace(pk=1)

        for role in ("BUILDING_MANAGER", "BUILDING_STAFF"):
            with self.subTest(role=role):
                actor = self.make_actor(
                    "STAFF",
                    staff_profile=SimpleNamespace(
                        pk=1,
                        role=role,
                        status="ACTIVE",
                        building=building,
                    ),
                )

                navigation = self.get_navigation(
                    actor,
                    "profiles:staff-self",
                )

                self.assertTrue(
                    navigation["show_my_staff_profile"],
                )
                self.assertTrue(
                    navigation["my_staff_profile_active"],
                )
                self.assertFalse(navigation["staff_active"])

                self.assertEqual(
                    navigation["show_staff"],
                    role == "BUILDING_MANAGER",
                )  
    
    def test_campus_placement_navigation_respects_role(self):
        """Only authorized institutional actors receive the link."""
        cases = (
            ("ADMIN", True),
            ("STUDENT", True),
            ("STAFF", False),
        )

        for role, expected in cases:
            with self.subTest(role=role):
                navigation = self.get_navigation(
                    self.make_actor(role),
                )

                self.assertEqual(
                    navigation["show_campus_placements"],
                    expected,
                )

    def test_campus_placement_directory_is_current(self):
        navigation = self.get_navigation(
            self.make_actor("ADMIN"),
            "profiles:campus-assignment-list",
        )

        self.assertTrue(
            navigation["campus_placements_current"],
        )

        self.assertTrue(
            navigation["campus_placements_active"],
        )

        self.assertFalse(
            navigation["students_active"],
        )

        self.assertFalse(
            navigation["enrollments_active"],
        )

    def test_global_campus_creation_activates_placement_navigation(self):
        navigation = self.get_navigation(
            self.make_actor("ADMIN"),
            "profiles:campus-assignment-create",
        )

        self.assertTrue(
            navigation["campus_placements_active"],
        )

        self.assertFalse(
            navigation["campus_placements_current"],
        )

    def test_scoped_campus_creation_activates_only_placement_navigation(
        self,
    ):
        url = reverse(
            "profiles:student-campus-assignment-create",
            args=[1],
        )

        request = self.factory.get(url)

        request.user = self.make_actor("ADMIN")

        request.resolver_match = resolve(request.path)

        navigation = get_workspace_navigation({
            "request": request,
        })

        self.assertTrue(
            navigation["campus_placements_active"],
        )

        self.assertFalse(
            navigation["campus_placements_current"],
        )

        self.assertFalse(
            navigation["students_active"],
        )

    def test_campus_lifecycle_routes_activate_placement_navigation(self):
        routes = (
            "profiles:campus-assignment-detail",
            "profiles:campus-assignment-arrival",
            "profiles:campus-assignment-transfer",
            "profiles:campus-assignment-end",
        )

        for route in routes:
            with self.subTest(route=route):
                request = self.factory.get(
                    reverse(route, args=[1]),
                )

                request.user = self.make_actor("ADMIN")

                request.resolver_match = resolve(request.path)

                navigation = get_workspace_navigation({
                    "request": request,
                })

                self.assertTrue(
                    navigation["campus_placements_active"],
                )

                self.assertFalse(
                    navigation["campus_placements_current"],
                )

                self.assertFalse(
                    navigation["students_active"],
                )

    def test_suspended_admin_has_no_campus_placement_navigation(self):
        actor = self.make_actor(
            "ADMIN",
            account_status="SUSPENDED",
        )

        navigation = self.get_navigation(actor)

        self.assertFalse(
            navigation["show_campus_placements"],
        )
                     