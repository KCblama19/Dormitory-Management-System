from functools import lru_cache
import gzip
from importlib.resources import files
import json
from pathlib import Path

from apps.core.timezones import timezone_choices


DATA_DIR = Path(__file__).with_name("geonames_data")
OTHER = "other"
NO_REGION = "none"


@lru_cache(maxsize=16)
def country_data(country):
    if len(country) == 2 and country.isascii() and country.isalpha() and country.isupper():
        try:
            with gzip.open(DATA_DIR / f"{country}.json.gz", "rt", encoding="utf-8") as source:
                return json.load(source)
        except FileNotFoundError:
            pass
    return {"regions": {}, "places": {}}


def region_choices(country):
    return sorted(country_data(country)["regions"].items(), key=lambda item: item[1].casefold())


def places_for_region(country, region):
    if region == OTHER or not region:
        return []
    key = "" if region == NO_REGION else region
    return country_data(country)["places"].get(key, [])


@lru_cache(maxsize=1)
def country_timezones():
    valid = dict(timezone_choices())
    result = {}
    for line in files("tzdata").joinpath("zoneinfo", "zone.tab").read_text(encoding="utf-8").splitlines():
        if line and not line.startswith("#"):
            country, _, zone, *_ = line.split("\t")
            if zone in valid:
                result.setdefault(country, []).append(zone)
    return result
