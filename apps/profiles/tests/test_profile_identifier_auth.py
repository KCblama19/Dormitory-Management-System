"""Identifier ownership, claim state and login authorization."""

from datetime import date
from types import SimpleNamespace
from unittest.mock import patch

from django.test import TestCase

from apps.accounts.backends.profile_identifier_backend import ProfileIdentifierBackend
from apps.accounts.models import User
from apps.accounts.services.claim_service import ClaimService


class ProfileIdentifierAuthenticationTests(TestCase):
    def test_admin_logs_in_using_email(self):
        admin = User.objects.create_superuser(
            email="system@example.com", password="admin-credential-123",
            date_of_birth=date(1980, 1, 1),
        )
        backend = ProfileIdentifierBackend()
        self.assertEqual(
            backend.authenticate(None, username=admin.email, password="admin-credential-123"),
            admin,
        )

    def test_temporary_password_cannot_be_used_for_normal_login(self):
        account = User.objects.create_student(
            password="temporary-credential-123", date_of_birth=date(2003, 4, 8),
        )
        backend = ProfileIdentifierBackend()
        self.assertIsNone(
            backend.authenticate(None, username=account.username, password="temporary-credential-123")
        )

    def test_claim_resolution_uses_student_profile_not_user_field(self):
        account = User.objects.create_student(
            password="temporary-credential-123", date_of_birth=date(2003, 4, 8),
        )
        profile = SimpleNamespace(user=account)
        module = "apps.accounts.services.claim_service"
        with (
            patch(f"{module}.Student.objects.with_user") as students,
            patch(f"{module}.Staff.objects.with_user") as staff,
        ):
            students.return_value.filter.return_value.first.return_value = profile
            staff.return_value.filter.return_value.first.return_value = None
            self.assertEqual(ClaimService.find_claim_user("1000000001"), account)
            self.assertEqual(
                ClaimService.verify_user_credentials(
                    identifier="1000000001", temp_password="temporary-credential-123"
                ), account,
            )

    def test_ambiguous_student_and_staff_id_is_rejected(self):
        module = "apps.accounts.services.claim_service"
        with (
            patch(f"{module}.Student.objects.with_user") as students,
            patch(f"{module}.Staff.objects.with_user") as staff,
        ):
            students.return_value.filter.return_value.first.return_value = SimpleNamespace(user=object())
            staff.return_value.filter.return_value.first.return_value = SimpleNamespace(user=object())
            self.assertIsNone(ClaimService.find_claim_user("CONFLICT"))
