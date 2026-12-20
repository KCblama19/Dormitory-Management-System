import os
import runpy
import secrets
from pathlib import Path
from unittest.mock import patch

from cryptography.fernet import Fernet
from django.core.exceptions import ImproperlyConfigured
from django.test import RequestFactory, SimpleTestCase, override_settings

from config.exception_filter import ProductionExceptionReporterFilter


class ProductionSettingsTests(SimpleTestCase):
    def load_settings(self, **overrides):
        environment = {
            "DJANGO_ENVIRONMENT": "production",
            "DJANGO_DEBUG": "true",
            "DJANGO_SECRET_KEY": secrets.token_urlsafe(48),
            "DJANGO_ALLOWED_HOSTS": "housing.example.test",
            "DJANGO_STATIC_ROOT": str(Path(__file__).resolve().parents[2] / "p135-static-fixture"),
            "DB_NAME": "p13_fixture",
            "DB_USER": "p13_fixture_user",
            "DB_PASSWORD": "fixture-only",
            "DB_HOST": "db.example.test",
            "PROFILE_IMPORT_CREDENTIAL_KEY": Fernet.generate_key().decode(),
            **overrides,
        }
        with patch.dict(os.environ, environment, clear=True):
            with patch("dotenv.load_dotenv") as load_local_file:
                settings = runpy.run_path(str(Path(__file__).with_name("settings.py")))
                load_local_file.assert_not_called()
        return settings

    def test_production_enables_secure_defaults(self):
        configuration = self.load_settings()
        self.assertFalse(configuration["DEBUG"])
        self.assertTrue(configuration["SECURE_SSL_REDIRECT"])
        self.assertTrue(configuration["SESSION_COOKIE_SECURE"])
        self.assertTrue(configuration["CSRF_COOKIE_SECURE"])
        self.assertEqual(configuration["X_FRAME_OPTIONS"], "DENY")
        self.assertEqual(configuration["DATABASES"]["default"]["OPTIONS"]["sslmode"], "verify-full")
        self.assertIsNone(configuration.get("SECURE_PROXY_SSL_HEADER"))

    def test_proxy_and_hsts_are_explicit(self):
        configuration = self.load_settings(
            DJANGO_TRUST_PROXY_HTTPS="true",
            DJANGO_HSTS_SECONDS="31536000",
            DJANGO_HSTS_INCLUDE_SUBDOMAINS="true",
            DJANGO_HSTS_PRELOAD="true",
            DJANGO_CSRF_TRUSTED_ORIGINS="https://login.example.test:8443",
        )
        self.assertEqual(configuration["SECURE_PROXY_SSL_HEADER"], ("HTTP_X_FORWARDED_PROTO", "https"))
        self.assertEqual(configuration["SECURE_HSTS_SECONDS"], 31536000)
        self.assertEqual(configuration["CSRF_TRUSTED_ORIGINS"], ["https://login.example.test:8443"])

    def test_unsafe_configuration_fails_at_startup(self):
        for name, value in (
            ("DJANGO_SECRET_KEY", "placeholder"),
            ("DJANGO_ALLOWED_HOSTS", ""),
            ("DJANGO_ALLOWED_HOSTS", "*"),
            ("DJANGO_ALLOWED_HOSTS", ".example.test"),
            ("DJANGO_CSRF_TRUSTED_ORIGINS", "http://housing.example.test"),
            ("DJANGO_CSRF_TRUSTED_ORIGINS", "https://*.example.test"),
            ("DJANGO_TRUST_PROXY_HTTPS", "typo"),
            ("DJANGO_HSTS_PRELOAD", "true"),
            ("PROFILE_IMPORT_CREDENTIAL_KEY", "placeholder"),
            ("DB_NAME", ""),
            ("DB_SSLMODE", "disable"),
            ("DJANGO_STATIC_ROOT", ""),
            ("DJANGO_STATIC_ROOT", str(Path(__file__).resolve().parent.parent)),
        ):
            with self.subTest(name=name, value=value), self.assertRaises(ImproperlyConfigured):
                self.load_settings(**{name: value})

    def test_exception_filter_redacts_all_submitted_values(self):
        request = RequestFactory().post("/accounts/login/", {"password": "fixture-only"})
        reporter = ProductionExceptionReporterFilter()
        self.assertEqual(reporter.get_post_parameters(request)["password"], reporter.cleansed_substitute)

    @override_settings(
        ALLOWED_HOSTS=["housing.example.test"],
        SECURE_PROXY_SSL_HEADER=None,
        SECURE_SSL_REDIRECT=True,
        SECURE_HSTS_SECONDS=31536000,
        CSRF_COOKIE_SECURE=True,
    )
    def test_http_redirect_trust_and_https_response(self):
        host = "housing.example.test"
        response = self.client.get("/accounts/login/", HTTP_HOST=host, HTTP_X_FORWARDED_PROTO="https")
        self.assertRedirects(
            response, f"https://{host}/accounts/login/", status_code=301,
            fetch_redirect_response=False,
        )
        secured = self.client.get("/accounts/login/", secure=True, HTTP_HOST=host)
        self.assertEqual(secured.status_code, 200)
        self.assertTrue(secured.cookies["csrftoken"]["secure"])
        self.assertIn("max-age=31536000", secured["Strict-Transport-Security"])
