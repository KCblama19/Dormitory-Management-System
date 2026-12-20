"""Regression tests for the database cleanup incident guard."""
from unittest.mock import Mock

from django.core.exceptions import ImproperlyConfigured
from django.test import SimpleTestCase

from config.guarded_postgresql.base import DatabaseCreation


class DatabaseGuardTests(SimpleTestCase):
    def test_application_target_is_rejected_before_opening_a_cursor(self):
        connection = Mock()
        connection.settings_dict = {
            "HOST": "127.0.0.1", "PORT": "5432", "USER": "dms_user",
            "NAME": "dorm_system_rebuild",
        }
        creation = DatabaseCreation(connection)
        with self.assertRaises(ImproperlyConfigured):
            creation._verify_test_target("dorm_system_rebuild")
        connection._nodb_cursor.assert_not_called()

    def test_other_database_names_are_rejected_even_with_test_credentials(self):
        connection = Mock()
        connection.settings_dict = {
            "HOST": "127.0.0.1", "PORT": "55483", "USER": "campusdorm_test",
            "NAME": "campusdorm_isolated",
        }
        creation = DatabaseCreation(connection)
        with self.assertRaises(ImproperlyConfigured):
            creation._verify_test_target("campusdorm_isolated")
        connection._nodb_cursor.assert_not_called()
