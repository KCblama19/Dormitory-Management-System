"""Keep failure experiments off the development and benchmark databases."""
from benchmarks.p13_3.benchmark_settings import *  # noqa: F403

DATABASES["default"]["NAME"] = "campusdorm_reliability"
DATABASES["default"]["TEST"] = {"NAME": "test_campusdorm_reliability"}
ISOLATED_TEST_TARGET = ("127.0.0.1", str(DATABASES["default"]["PORT"]),
                        DATABASES["default"]["USER"], DATABASES["default"]["TEST"]["NAME"])
