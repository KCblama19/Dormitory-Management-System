"""Keep failure experiments off the development and benchmark databases."""
from benchmarks.p13_3.benchmark_settings import *  # noqa: F403

DATABASES["default"]["NAME"] = "campusdorm_reliability"
