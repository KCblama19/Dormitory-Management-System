"""Tests for temporary institutional credential generation."""

from unittest.mock import patch

from django.test import SimpleTestCase

from apps.accounts.utils.credentials import (
    generate_temporary_password,
)


class TemporaryCredentialTests(SimpleTestCase):
    """Verify the shared credential-generation contract."""

    def test_generator_requests_secure_random_bytes(self):
        """Preserve the established credential entropy and format."""

        with patch(
            "apps.accounts.utils.credentials.secrets.token_urlsafe",
            return_value="example-random-value",
        ) as token_generator:

            password = generate_temporary_password()

        token_generator.assert_called_once_with(24)

        self.assertEqual(
            password,
            "Pexample-random-value",
        )

    def test_generated_password_has_expected_format(self):
        password = generate_temporary_password()

        # Twenty-four bytes produce 32 URL-safe Base64 characters,
        # followed here by the existing one-character prefix.
        self.assertEqual(len(password), 33)

        self.assertRegex(
            password,
            r"^P[A-Za-z0-9_-]{32}$",
        )

    def test_separate_calls_generate_distinct_passwords(self):
        first = generate_temporary_password()
        second = generate_temporary_password()

        self.assertNotEqual(first, second)