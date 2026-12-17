"""Exercise deployment failure signals against an isolated synthetic restore target."""

import argparse
import json
import os
import shutil
import socket
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic, sleep

import psycopg


def run_failure(command, env, diagnostic):
    result = subprocess.run(command, env=env, capture_output=True, text=True, timeout=45)
    combined = result.stdout + result.stderr
    assert result.returncode != 0 and diagnostic in combined
    assert all(not env[name] or env[name] not in combined for name in ("DB_PASSWORD", "DJANGO_SECRET_KEY"))
    return result.returncode


def startup(env):
    result = subprocess.run(
        [sys.executable, "-m", "benchmarks.p13_5.evaluate", "startup"],
        env=env, capture_output=True, text=True, check=True, timeout=30,
    )
    return json.loads(result.stdout)["readiness_http"]


def wait_for_session(observer, application_name, wait_event_type):
    deadline = monotonic() + 10
    while monotonic() < deadline:
        observer.execute("SELECT pg_stat_clear_snapshot()")
        activity = observer.execute(
            "SELECT pid FROM pg_stat_activity WHERE application_name=%s "
            "AND datname=current_database() AND wait_event_type=%s",
            (application_name, wait_event_type),
        ).fetchone()
        if activity:
            return activity
        sleep(0.05)
    raise RuntimeError(f"{application_name} did not reach its controlled wait.")


def interrupted_scheduler(env):
    command = [sys.executable, "manage.py", "run_operational_maintenance", "sessions"]
    with psycopg.connect(
        host=env["DB_HOST"], port=env["DB_PORT"], dbname=env["DB_NAME"],
        user=env["DB_USER"], password=env["DB_PASSWORD"], autocommit=True,
    ) as observer:
        with observer.transaction():
            observer.execute("LOCK TABLE django_session IN ACCESS EXCLUSIVE MODE")
            application_name = "p135-scheduler-interrupt"
            with subprocess.Popen(
                command, env=env | {"PGAPPNAME": application_name},
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            ) as scheduler:
                try:
                    activity = wait_for_session(observer, application_name, "Lock")
                finally:
                    if scheduler.poll() is None:
                        scheduler.kill()
                    scheduler.wait(timeout=10)
                assert scheduler.returncode != 0
            assert observer.execute("SELECT pg_terminate_backend(%s, 5000)", activity).fetchone() == (True,)
    subprocess.run(command, env=env, capture_output=True, check=True, timeout=30)
    return "blocked scheduler interrupted; next invocation completed"


def interrupted_restore(args, env):
    pg_env = {key: value for key, value in env.items() if not key.upper().startswith("PG")}
    pg_env.update(PGPASSFILE=env["PGPASSFILE"], PGHOST=env["DB_HOST"], PGPORT=env["DB_PORT"],
                  PGUSER=env["DB_USER"], PGSSLMODE="disable", PGAPPNAME="p135-interrupt")
    with psycopg.connect(
        host=env["DB_HOST"], port=env["DB_PORT"], dbname=args.empty,
        user=env["DB_USER"], password=env["DB_PASSWORD"], autocommit=True,
    ) as observer:
        assert observer.execute("SELECT to_regclass('public.django_migrations')").fetchone() == (None,)
        observer.execute(
            "CREATE FUNCTION public.pause_restore() RETURNS event_trigger LANGUAGE plpgsql "
            "AS $$ BEGIN PERFORM pg_sleep(30); END $$"
        )
        observer.execute("CREATE EVENT TRIGGER p135_pause ON ddl_command_start EXECUTE FUNCTION public.pause_restore()")
        with subprocess.Popen(
            ["pg_restore", "-w", "--dbname", args.empty, "--single-transaction",
             "--no-owner", "--no-privileges", args.backup / "database.dump"],
            env=pg_env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        ) as restore:
            try:
                activity = wait_for_session(observer, "p135-interrupt", "Timeout")
            finally:
                if restore.poll() is None:
                    restore.kill()
                restore.wait(timeout=10)
            assert restore.returncode != 0
        # Explicitly terminate the synthetic backend while the injected sleep holds it open.
        assert observer.execute("SELECT pg_terminate_backend(%s, 5000)", activity).fetchone() == (True,)
        assert observer.execute("SELECT to_regclass('public.django_migrations')").fetchone() == (None,)
        assert observer.execute("SELECT count(*) FROM pg_tables WHERE schemaname='public'").fetchone() == (0,)
    return "client and backend interrupted during DDL; zero application tables"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("backup", type=Path)
    parser.add_argument("empty", help="An empty restore_p135_fault_ database in the isolated benchmark cluster.")
    args = parser.parse_args()
    env = dict(os.environ)
    if (
        env.get("DB_HOST") != "127.0.0.1" or env.get("DB_PORT", "5432") == "5432"
        or not env.get("DB_NAME", "").startswith("restore_p135_")
        or not args.empty.startswith("restore_p135_fault_")
    ):
        parser.error("Use the isolated P13.5 benchmark source and disposable restore target.")
    python = sys.executable
    wsgi = [python, "-c", "import config.wsgi"]
    worker = [python, "manage.py", "process_profile_imports"]
    outcomes = {
        "missing_key_wsgi_exit": run_failure(wsgi, env | {"DJANGO_SECRET_KEY": ""}, "DJANGO_SECRET_KEY"),
        "invalid_worker_key_exit": run_failure(
            worker, env | {"PROFILE_IMPORT_CREDENTIAL_KEY": "invalid"}, "PROFILE_IMPORT_CREDENTIAL_KEY",
        ),
        "invalid_password_readiness": startup(env | {"DB_PASSWORD": "wrong-synthetic-password"}),
        "readonly_migration_exit": run_failure(
            [python, "manage.py", "migrate", "--noinput"],
            env | {"DB_NAME": args.empty, "PGOPTIONS": "-c default_transaction_read_only=on"},
            "read-only transaction",
        ),
    }
    with socket.socket() as occupied:
        occupied.bind(("127.0.0.1", 0))
        outcomes["unavailable_database_readiness"] = startup(env | {"DB_PORT": str(occupied.getsockname()[1])})
    assert outcomes["invalid_password_readiness"] == outcomes["unavailable_database_readiness"] == 503
    with psycopg.connect(
        host=env["DB_HOST"], port=env["DB_PORT"], dbname=env["DB_NAME"],
        user=env["DB_USER"], password=env["DB_PASSWORD"],
    ) as database:
        system_id = str(database.execute("SELECT system_identifier FROM pg_control_system()").fetchone()[0])
    archive_command = [
        python, "deploy/database_archive.py", "restore", args.backup,
        "--host", env["DB_HOST"], "--port", env["DB_PORT"], "--user", env["DB_USER"],
        "--database", env["DB_NAME"], "--sslmode", "disable", "--system-id",
    ]
    outcomes["wrong_cluster_restore_exit"] = run_failure(
        [*archive_command, "0"], env, "identity differs",
    )
    outcomes["occupied_target_restore_exit"] = run_failure(
        [*archive_command, system_id], env, "Restore target contains objects",
    )
    with TemporaryDirectory() as scratch:
        copy = Path(scratch) / "backup"
        shutil.copytree(args.backup, copy)
        with (copy / "database.dump").open("ab") as archive:
            archive.write(b"corrupt")
        verify = [python, "deploy/database_archive.py", "verify", copy]
        outcomes["corrupt_archive_exit"] = run_failure(verify, env, "checksum")
        (copy / "manifest.json").unlink()
        outcomes["incomplete_archive_exit"] = run_failure(verify, env, "manifest is missing")
        outcomes["missing_static_exit"] = run_failure(
            [python, "deploy/verify_static.py", scratch], env, "manifest is missing",
        )
    outcomes["interrupted_scheduler"] = interrupted_scheduler(env)
    outcomes["interrupted_restore"] = interrupted_restore(args, env)
    print(json.dumps(outcomes, indent=2))


if __name__ == "__main__":
    main()
