"""Tests for the account identity helpers used during provisioning."""

from datetime import date, timedelta

from django.test import SimpleTestCase

from apps.accounts.models import User
from apps.accounts.utils.identity import generate_internal_username, get_user_age


class IdentityUtilityTests(SimpleTestCase):
    def test_internal_usernames_use_the_current_account_type_choices(self):
        cases = (
            (User.AccountType.STUDENT, "STUDENT"),
            (User.AccountType.STAFF, "STAFF"),
            (User.AccountType.ADMIN, "ADMIN"),
            (None, "USER"),
        )
        for role, prefix in cases:
            with self.subTest(role=role):
                self.assertRegex(
                    generate_internal_username(role),
                    rf"^{prefix}_[0-9a-f]{{10}}$",
                )

    def test_generated_usernames_do_not_repeat_in_normal_usage(self):
        self.assertNotEqual(
            generate_internal_username(User.AccountType.STUDENT),
            generate_internal_username(User.AccountType.STUDENT),
        )

    def test_age_is_based_on_completed_years(self):
        today = date.today()
        birthday = date(today.year - 16, today.month, today.day)
        self.assertEqual(get_user_age(birthday), 16)

    def test_future_date_of_birth_is_rejected(self):
        with self.assertRaises(ValueError):
            get_user_age(date.today() + timedelta(days=1))
