"""Require an explicitly isolated PostgreSQL target for Django test databases."""
from django.core.exceptions import ImproperlyConfigured
from django.db import connections
from django.test.runner import DiscoverRunner

from config.guarded_postgresql.base import verified_test_target


class IsolatedTestRunner(DiscoverRunner):
    def setup_databases(self, **kwargs):
        if self.parallel > 1:
            raise ImproperlyConfigured("Run serial tests in the dedicated cluster.")
        database = connections["default"].settings_dict
        verified_test_target(database, database["TEST"]["NAME"])
        return super().setup_databases(**kwargs)

    def teardown_databases(self, old_config, **kwargs):
        if old_config:
            database = connections["default"].settings_dict
            verified_test_target(database, database["NAME"])
        return super().teardown_databases(old_config, **kwargs)
