"""PostgreSQL backend with fail-closed test database destruction."""
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.db.backends.postgresql.base import DatabaseWrapper as PostgreSQLWrapper
from django.db.backends.postgresql.creation import DatabaseCreation as PostgreSQLCreation


def verified_test_target(database, name):
    """Require the explicitly configured isolated role, server and database."""
    target = getattr(settings, "ISOLATED_TEST_TARGET", None)
    actual = (database["HOST"], str(database["PORT"]), database["USER"], name)
    if not target or actual != target or actual[0] != "127.0.0.1" or actual[1] == "5432":
        raise ImproperlyConfigured("Refusing test database operations outside the dedicated cluster.")
    return target


class DatabaseCreation(PostgreSQLCreation):
    def _verify_test_target(self, target):
        database = self.connection.settings_dict
        host, port, role, _ = verified_test_target(database, target)
        with self._nodb_cursor() as cursor:
            cursor.execute("SELECT inet_server_addr(), inet_server_port(), current_user")
            address, actual_port, user = cursor.fetchone()
            if (str(address), str(actual_port), user) != (host, port, role):
                raise ImproperlyConfigured("PostgreSQL test server identity differs from the expected target.")

    def _create_test_db(self, verbosity, autoclobber, keepdb=False):
        self._verify_test_target(self._get_test_db_name())
        return super()._create_test_db(verbosity, autoclobber, keepdb)

    def _clone_test_db(self, suffix, verbosity, keepdb=False):
        raise ImproperlyConfigured("Parallel test database clones are disabled for the isolated cluster.")

    def _destroy_test_db(self, test_database_name, verbosity):
        self._verify_test_target(test_database_name)
        return super()._destroy_test_db(test_database_name, verbosity)


class DatabaseWrapper(PostgreSQLWrapper):
    creation_class = DatabaseCreation
