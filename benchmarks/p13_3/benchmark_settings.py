"""Isolated settings shared by benchmark and regression commands."""
import os
from unittest.mock import patch

os.environ.update(
    DJANGO_ENVIRONMENT="development",
    DJANGO_SECRET_KEY="synthetic-campusdorm-benchmark-settings",
    DJANGO_DEBUG="false",
    DJANGO_ALLOWED_HOSTS="testserver,localhost,127.0.0.1",
    DB_NAME="campusdorm_benchmark",
    DB_USER=os.environ.get("BENCH_DB_USER", "benchmark"),
    DB_PASSWORD=os.environ.get("BENCH_DB_PASSWORD", "disposable"),
    DB_HOST="127.0.0.1",
    DB_PORT=os.environ.get("BENCH_DB_PORT", "55483"),
)
if not 1024 <= int(os.environ["DB_PORT"]) <= 65535 or os.environ["DB_PORT"] == "5432":
    raise ValueError("Set BENCH_DB_PORT to the dedicated local cluster's port")

with patch("dotenv.load_dotenv"):
    from config.settings import *  # noqa: F403

DATABASES["default"]["OPTIONS"] = {"options": "-c statement_timeout=15000"}
PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]
EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"

if os.environ.get("BENCH_CONTENTION") == "1":
    DATABASES["default"]["TEST"] = {"NAME": "test_campusdorm_benchmark_contention"}

# Register only the dedicated benchmark test database with the guarded backend.
DATABASES["default"].setdefault("TEST", {"NAME": "test_campusdorm_benchmark"})
ISOLATED_TEST_TARGET = ("127.0.0.1", str(DATABASES["default"]["PORT"]),
                        DATABASES["default"]["USER"], DATABASES["default"]["TEST"]["NAME"])
