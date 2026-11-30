
"""Regression tests for optional institutional account emails."""

from datetime import date

from django.core.exceptions import ValidationError
from django.test import TestCase

from apps.accounts.models import User


class OptionalAccountEmailTests(TestCase):
    """Verify that institutional accounts can omit email addresses."""

    PASSWORD = "AccountTestPassword123!"

    def test_multiple_accounts_can_exist_without_email(self) -> None:
        """Missing emails must be stored as NULL, not empty strings."""

        students = [
            User.objects.create_student(
                date_of_birth=date(2003, 6, 15),
                password=self.PASSWORD,
            )
            for _ in range(2)
        ]

        staff = [
            User.objects.create_staff(
                date_of_birth=date(1995, 5, 10),
                password=self.PASSWORD,
            )
            for _ in range(2)
        ]

        for account in students + staff:
            account.refresh_from_db()

            self.assertIsNone(account.email)
            self.assertFalse(account.is_claimed)

        self.assertEqual(
            User.objects.filter(email__isnull=True).count(),
            4,
        )

    def test_empty_email_is_normalized_to_null(self) -> None:
        """Explicitly clearing an optional email must preserve nullability."""

        student = User.objects.create_student(
            email="student@example.com",
            date_of_birth=date(2003, 6, 15),
            password=self.PASSWORD,
        )

        student.email = ""
        student.save(update_fields=["email"])
        student.refresh_from_db()

        self.assertIsNone(student.email)

    def test_duplicate_nonempty_email_is_rejected(self) -> None:
        """Optional email addresses must remain unique when supplied."""

        User.objects.create_student(
            email="institution@example.com",
            date_of_birth=date(2003, 6, 15),
            password=self.PASSWORD,
        )

        with self.assertRaises(ValidationError) as error:
            User.objects.create_staff(
                email="institution@example.com",
                date_of_birth=date(1995, 5, 10),
                password=self.PASSWORD,
            )

        self.assertIn("email", error.exception.message_dict)

    def test_administrator_requires_email(self) -> None:
        """The optional email rule must not weaken admin validation."""

        with self.assertRaises(ValidationError) as error:
            User.objects.create_user(
                account_type=User.AccountType.ADMIN,
                password=self.PASSWORD,
            )

        self.assertIn("email", error.exception.message_dict)
