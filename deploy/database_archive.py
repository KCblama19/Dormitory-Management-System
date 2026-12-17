"""Operate on a named PostgreSQL database using explicit connection identity."""

import argparse
import hashlib
import json
import os
import re
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from time import monotonic
from uuid import uuid4


def checksum(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def invoke(*command, env=None):
    try:
        result = subprocess.run(command, env=env, capture_output=True, text=True, check=True)
    except (OSError, subprocess.CalledProcessError):
        raise SystemExit(
            f"{command[0]} failed. Check the database connection, privileges, tool version "
            "and protected server logs."
        ) from None
    return result.stdout.strip()


def connection(args):
    # Use a protected password file and never inherit libpq service or startup options.
    env = {key: value for key, value in os.environ.items() if not key.upper().startswith("PG")}
    for key in ("PGPASSFILE", "PGSSLROOTCERT"):
        if key in os.environ:
            env[key] = os.environ[key]
    return env | {
        "PGHOST": args.host, "PGPORT": str(args.port), "PGUSER": args.user,
        "PGDATABASE": args.database, "PGSSLMODE": args.sslmode, "PGCONNECT_TIMEOUT": "5",
    }


def identity(args, env):
    result = invoke(
        "psql", "-XAtw", "-v", "ON_ERROR_STOP=1", "-c",
        "SELECT current_database(), system_identifier::text, current_user, "
        "current_setting('server_version') FROM pg_control_system()", env=env,
    ).split("|")
    if result[:3] != [args.database, args.system_id, args.user]:
        raise SystemExit("Connected database, cluster or operator identity differs from the request.")
    return result[3]


def checked_archive(directory):
    archive = directory / "database.dump"
    try:
        metadata = json.loads((directory / "manifest.json").read_text(encoding="utf-8"))
        if (
            metadata["format"] == 1
            and archive.stat().st_size == metadata["archive_bytes"]
            and checksum(archive) == metadata["sha256"]
        ):
            return archive, metadata
    except (OSError, ValueError, KeyError, TypeError):
        pass
    raise SystemExit("Backup manifest is missing or the archive failed size/checksum verification.")


def backup(args, env, version):
    root = args.directory.resolve(strict=True)
    if os.name == "posix" and root.stat().st_mode & 0o077:
        raise SystemExit("Backup root must be private (0700).")
    now = datetime.now(timezone.utc)
    directory = root / f"{now:%Y%m%dT%H%M%SZ}-{uuid4().hex[:12]}"
    directory.mkdir(mode=0o700)
    archive = directory / "database.dump"
    started = monotonic()
    invoke("pg_dump", "-w", "--format=custom", "--lock-wait-timeout=10s", "-f", archive, env=env)
    dump_seconds = monotonic() - started
    started = monotonic()
    invoke("pg_restore", "--exit-on-error", "--file", os.devnull, archive)
    metadata = {
        "format": 1, "utc": now.isoformat(), "release": args.release,
        "database": args.database, "system_id": args.system_id, "server_version": version,
        "archive_bytes": archive.stat().st_size, "sha256": checksum(archive),
        "dump_seconds": round(dump_seconds, 4), "verification_seconds": round(monotonic() - started, 4),
        "pg_dump": invoke("pg_dump", "--version"),
    }
    pending = directory / "manifest.pending"
    pending.write_text(json.dumps(metadata, indent=2) + "\n", encoding="utf-8")
    pending.rename(directory / "manifest.json")
    return {"backup": str(directory), **metadata}


def restore(args, env):
    archive, metadata = checked_archive(args.directory)
    if args.database == metadata["database"] or not re.fullmatch(r"restore_[a-z0-9_]+", args.database):
        raise SystemExit("Restore requires a separate database named restore_<unique identifier>.")
    empty = invoke(
        "psql", "-XAtw", "-v", "ON_ERROR_STOP=1", "-c",
        "SELECT NOT EXISTS (SELECT FROM pg_namespace WHERE nspname NOT IN "
        "('information_schema', 'pg_catalog', 'public') AND nspname !~ '^pg_') "
        "AND NOT EXISTS (SELECT FROM pg_depend WHERE refclassid = 'pg_namespace'::regclass "
        "AND refobjid = 'public'::regnamespace) "
        "AND NOT EXISTS (SELECT FROM pg_largeobject_metadata) "
        "AND NOT EXISTS (SELECT FROM pg_event_trigger) "
        "AND NOT EXISTS (SELECT FROM pg_extension WHERE extname <> 'plpgsql')",
        env=env,
    )
    if empty != "t":
        raise SystemExit("Restore target contains objects or could not be verified as empty.")
    started = monotonic()
    invoke(
        "pg_restore", "-w", "--dbname", args.database, "--single-transaction",
        "--no-owner", "--no-privileges", archive, env=env,
    )
    return {"restore_seconds": round(monotonic() - started, 4), "archive_sha256": metadata["sha256"]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("backup", "verify", "restore"))
    parser.add_argument("directory", type=Path)
    parser.add_argument("--host")
    parser.add_argument("--port", type=int, default=5432)
    parser.add_argument("--user")
    parser.add_argument("--database")
    parser.add_argument("--system-id")
    parser.add_argument("--sslmode", choices=("verify-full", "disable"), default="verify-full")
    parser.add_argument("--release")
    args = parser.parse_args()
    os.umask(0o077)
    if args.action == "verify":
        archive, result = checked_archive(args.directory)
        invoke("pg_restore", "--exit-on-error", "--file", os.devnull, archive)
    else:
        if not (
            re.fullmatch(r"[a-zA-Z0-9.:-]+", args.host or "")
            and 1 <= args.port <= 65535
            and all(re.fullmatch(r"[a-z_][a-z_0-9]{0,62}", item or "") for item in (args.user, args.database))
            and re.fullmatch(r"[0-9]+", args.system_id or "")
            and (args.sslmode != "disable" or args.host in {"127.0.0.1", "::1"})
        ):
            parser.error("Supply exact host, port, database, operator role and cluster system identifier.")
        if args.action == "backup" and not re.fullmatch(r"[a-f0-9]{40}", args.release or ""):
            parser.error("Supply the full deployed Git commit as --release.")
        env = connection(args)
        version = identity(args, env)
        result = backup(args, env, version) if args.action == "backup" else restore(args, env)
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
