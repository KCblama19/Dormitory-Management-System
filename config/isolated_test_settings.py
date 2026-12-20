"""Dedicated local PostgreSQL cluster for CampusDorm tests and browser previews."""
import os
from unittest.mock import patch

os.environ.update(
    DJANGO_ENVIRONMENT="development",
    DJANGO_SECRET_KEY="synthetic-campusdorm-isolated-tests",
    DJANGO_ALLOWED_HOSTS="testserver,localhost,127.0.0.1",
    DB_NAME="campusdorm_isolated",
    DB_HOST="127.0.0.1",
    DB_PORT="55483",
    DB_USER="campusdorm_test",
    DB_PASSWORD="disposable-test-only",
)

with patch("dotenv.load_dotenv"):
    from config.settings import *  # noqa: F403

DATABASES["default"]["TEST"] = {"NAME": "test_campusdorm_isolated"}
TEST_RUNNER = "config.test_runner.IsolatedTestRunner"
PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]
EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"
ISOLATED_TEST_TARGET = ("127.0.0.1", "55483", "campusdorm_test", "test_campusdorm_isolated")
