"""Convert local GeoNames dumps to compressed country reference files."""

import argparse
from collections import defaultdict
from datetime import datetime, timezone
import gzip
import hashlib
import io
import json
from pathlib import Path
from zipfile import ZipFile


def prepare(admin_file, city_file, output):
    regions = defaultdict(dict)
    places = defaultdict(lambda: defaultdict(list))
    output.mkdir(parents=True, exist_ok=True)
    with admin_file.open(encoding="utf-8") as source:
        for line in source:
            code, name, ascii_name, _ = line.rstrip("\n").split("\t")
            country, admin = code.split(".", 1)
            regions[country][admin] = name if len(name) <= 100 else ascii_name

    with ZipFile(city_file) as archive:
        entry = archive.getinfo("cities500.txt")
        with io.TextIOWrapper(archive.open(entry), encoding="utf-8") as source:
            for line in source:
                fields = line.rstrip("\n").split("\t")
                country, admin, zone = fields[8], fields[10], fields[17]
                name = fields[1] if len(fields[1]) <= 100 else fields[2]
                if len(country) != 2 or not country.isascii() or not country.isupper():
                    continue
                admin = admin if admin in regions[country] else ""
                if name and len(name) <= 100:
                    places[country][admin].append([fields[0], name, fields[2], zone])

    for country in sorted(regions.keys() | places.keys()):
        rows = places[country]
        for group in rows.values():
            group.sort(key=lambda row: (row[1].casefold(), row[0]))
        payload = {"regions": regions[country], "places": rows}
        content = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
        (output / f"{country}.json.gz").write_bytes(gzip.compress(content.encode(), mtime=0))

    metadata = {
        "source": "https://download.geonames.org/export/dump/",
        "attribution": "Contains modified GeoNames data, www.geonames.org",
        "license": "https://creativecommons.org/licenses/by/4.0/",
        "cities500_zip_entry_timestamp": datetime(*entry.date_time).isoformat(),
        "sources": {
            path.name: {
                "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                "local_file_mtime_utc": datetime.fromtimestamp(
                    path.stat().st_mtime, timezone.utc
                ).isoformat(),
            }
            for path in (admin_file, city_file)
        },
    }
    (output / "source.json").write_text(json.dumps(metadata, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("admin_file", type=Path)
    parser.add_argument("city_file", type=Path)
    parser.add_argument(
        "--output", type=Path, default=Path("apps/accommodations/geonames_data")
    )
    args = parser.parse_args()
    prepare(args.admin_file, args.city_file, args.output)
