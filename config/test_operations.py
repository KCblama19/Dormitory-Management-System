from concurrent.futures import ThreadPoolExecutor
from io import StringIO
import logging
import socket
from unittest.mock import patch

from django.core.management import call_command
from django.db import connection, connections
from django.test import Client, SimpleTestCase, TransactionTestCase, override_settings
from django.urls import reverse

from apps.accounts.models import AuthThrottleBucket
from apps.core.db.advisory import exclusive_execution
from config.operational_logging import OperationalFormatter


class OperationalLoggingTests(SimpleTestCase):
    def test_formatter_does_not_emit_django_message_or_exception(self):
        secret = "synthetic-sensitive-credential"
        try:
            raise ValueError(secret)
        except ValueError:
            import sys
            record = logging.LogRecord(
                "django.request", logging.ERROR, __file__, 1, secret, (), sys.exc_info(),
            )
        record.operational = {"request_id": "correlation", "payload": secret}
        result = OperationalFormatter().format(record)
        self.assertIn("correlation", result)
        self.assertNotIn(secret, result)


class HealthProbeTests(TransactionTestCase):
    def test_dependency_failure_affects_readiness_only_and_has_generic_response(self):
        ready = reverse("health-ready")
        self.assertEqual(self.client.get(ready).json(), {"status": "ok"})
        with socket.socket() as unused:
            unused.bind(("127.0.0.1", 0))
            offline_database = connection.copy(alias="offline")
            offline_database.settings_dict.update(HOST="127.0.0.1", PORT=unused.getsockname()[1])
            with patch.object(connections["default"], "copy", return_value=offline_database):
                response = self.client.get(ready)
                self.assertEqual(response.status_code, 503)
                self.assertEqual(response.json(), {"status": "unavailable"})
                live = self.client.get(reverse("health-live"))
                self.assertEqual(live.status_code, 200)
                self.assertIn("no-store", live["Cache-Control"])
                self.assertIn("X-Request-ID", live)
        self.assertEqual(self.client.get(ready).status_code, 200)


@override_settings(AUTH_THROTTLE_ENABLED=True, AUTH_THROTTLE_TRUSTED_PROXIES=set())
class AuthenticationBudgetTests(TransactionTestCase):
    def test_independent_connections_share_budget_and_ignore_forwarded_headers(self):
        url = reverse("accounts:login")

        def try_login(attempt):
            try:
                response = Client().post(
                    url, {"identifier": "SYNTHETIC" if attempt % 2 else "synthetic", "password": "invalid"},
                    REMOTE_ADDR="192.0.2.100", HTTP_X_REAL_IP=f"198.51.100.{attempt + 1}",
                    HTTP_X_FORWARDED_FOR=f"203.0.113.{attempt + 1}",
                )
                return response.status_code
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=4) as pool:
            responses = list(pool.map(try_login, range(18)))
        self.assertEqual(responses.count(200), 16)
        self.assertEqual(responses.count(429), 2)
        self.assertEqual(AuthThrottleBucket.objects.count(), 2)
        response = Client().post(
            url, {"identifier": "synthetic", "password": "invalid"}, REMOTE_ADDR="192.0.2.101",
        )
        self.assertEqual(response.status_code, 200)


class MaintenanceCommandTests(TransactionTestCase):
    def test_overlapping_task_is_skipped_and_repeated_execution_is_safe(self):
        def housing_run():
            try:
                output = StringIO()
                call_command("run_operational_maintenance", "housing", stdout=output)
                return output.getvalue()
            finally:
                connections.close_all()

        with exclusive_execution(13402, 1), ThreadPoolExecutor(max_workers=1) as worker:
            output = worker.submit(housing_run).result(timeout=10)
        self.assertNotIn("Expired 0, skipped 0", output)
        self.assertIn("Marked overdue: 0", output)
        for _ in range(2):
            self.assertIn("Expired 0, skipped 0", housing_run())
