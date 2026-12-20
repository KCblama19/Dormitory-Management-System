"""Check collected content, manifest destinations and pinned vendor integrity."""

import argparse
import base64
import hashlib
import json
import re
from pathlib import Path


def verify(root):
    repository = Path(__file__).resolve().parents[1]
    try:
        manifest = json.loads((root / "staticfiles.json").read_text(encoding="utf-8"))
        paths = manifest["paths"]
    except (OSError, ValueError, TypeError, KeyError):
        raise SystemExit("The collected static manifest is missing or invalid.") from None
    root = root.resolve()
    if not isinstance(paths, dict) or not paths:
        raise SystemExit("The collected static manifest has no application assets.")
    for name in paths.values():
        asset = (root / name).resolve()
        if not asset.is_relative_to(root) or not asset.is_file():
            raise SystemExit("A collected manifest asset is missing or outside the static root.")
        version = re.search(r"\.([0-9a-f]{12})(?:\.[^/]+)?$", name)
        checksum = hashlib.md5(asset.read_bytes(), usedforsecurity=False).hexdigest()[:12]
        if version is None or checksum != version[1]:
            raise SystemExit(f"Manifest content hash differs for {name}.")
    document = (repository / "docs/P13_2_A_SELF_HOSTED_ASSETS.md").read_text(encoding="utf-8")
    pinned = re.findall(r"^\| `([^`]+)` \| `([A-Za-z0-9+/=]+)` \|$", document, re.MULTILINE)
    if not pinned or set(name for name, _ in pinned) != {
        path.relative_to(root / "vendor").as_posix()
        for path in (root / "vendor").rglob("*")
        if path.is_file()
    }:
        raise SystemExit("Collected vendor inventory differs from the pinned release.")
    for name, expected in pinned:
        digest = hashlib.sha384((root / "vendor" / name).read_bytes()).digest()
        if base64.b64encode(digest).decode("ascii") != expected:
            raise SystemExit(f"Vendor integrity check failed for {name}.")
    for name in ("css/base.css", "js/date-picker.js"):
        if paths.get(name, name) == name:
            raise SystemExit(f"Expected a versioned manifest entry for {name}.")
    return {"application_manifest_entries": len(paths), "vendor_hashes_verified": len(pinned)}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    print(json.dumps(verify(parser.parse_args().root)))
