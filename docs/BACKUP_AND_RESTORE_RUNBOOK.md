# CampusDorm backup and restore runbook

CampusDorm stores roster uploads, reviewed input, generated reports' source data, audit records and encrypted credential envelopes in PostgreSQL. Credential receipts are generated on authorized, reauthenticated requests. The current application has no persistent filesystem media namespace or public media mapping. Collectstatic output is rebuildable from the release. If a future deployment adds persistent files, pause every database and file writer, snapshot both while quiesced, record both snapshots in one recovery manifest and verify them together before reopening writes.

## Set up backup access

Use a protected operator account and a 0700 directory on an encrypted filesystem. The backup role needs CONNECT and sufficient read privileges on all application tables and sequences. Provision the target and control grants with the database administrator. For identity checks, grant the operator access to `pg_catalog.pg_control_system()` if needed and record the system identifier independently. A dedicated restore operator must own the fresh target and be its only application-capable writer throughout the restore. Provision the restore target from template0 and prevent runtime processes from connecting until verification is complete. Configure SCRAM authentication and a 0600 `PGPASSFILE`; set `PGSSLROOTCERT` for a remote server. Use network isolation even on local installations.

Keep runtime and operator credentials, the Django secret and Fernet key, TLS renewal details and any encryption recovery keys in a separate restricted secret recovery mechanism. Credential delivery needs both original application keys. Django's secret authenticates the version that binds a receipt to its account, and the Fernet key decrypts the envelope. Back up the non-secret host configuration, package versions, PostgreSQL role and grant definitions, version-controlled release and migration inventory separately. Store a recovery reference with the encrypted archive. Avoid whole-host environment or global-role dumps that export password material. The archive contains password hashes and protected institutional data and must be handled as sensitive.

## Back up and verify

Run from the deployed release. Replace all example values and supply the cluster ID from the operator inventory. The example uses remote TLS verification. Single-host operators may add `--sslmode disable` only for a loopback PostgreSQL host. For a release backup first drain and stop all application writers and schema changes, and capture `python manage.py showmigrations --plan` in the protected release record.

```sh
umask 077
export PGPASSFILE=/secure/campusdorm/operator.pgpass
export PGSSLROOTCERT=/secure/campusdorm/postgresql-ca.pem
mkdir -p -m 700 /secure/campusdorm/archives
python deploy/database_archive.py backup /secure/campusdorm/archives \
  --host db.example.invalid --port 5432 --user campusdorm_backup \
  --database campusdorm --system-id "$SOURCE_SYSTEM_ID" --release "$DEPLOYED_COMMIT"
python deploy/database_archive.py verify "$BACKUP_DIRECTORY"
```

The script checks identity, runs pg_dump in custom format, reads the full archive through pg_restore, calculates SHA-256 and publishes a completion manifest only after those checks. Use the printed directory for verification and export. An incomplete directory without `manifest.json` is a failed backup. Preserve it privately for diagnosis until an operator classifies it. The checksum detects accidental changes and needs an authenticated encrypted off-host transport and protected manifest against deliberate changes. Use encrypted storage under an independent operator identity, and periodically restore from the off-host copy. PostgreSQL provides a consistent database snapshot even during ordinary operations. Quiescing writers at release time also defines a clear rollback cutover.

## Restore and validate

1. Fetch the archive and manifest to protected storage, verify their provenance, and run `verify` before connecting to a target. Cross-check the source database, archive date and release commit against the incident scope.
2. On the intended isolated cluster, create a new empty database such as `restore_campusdorm_20261217t1000z` with the restore operator as owner. Confirm its name and independently recorded cluster ID, free space, client/server compatibility and isolation. Pause all web, worker and scheduler traffic to this target.
3. Run the following. Ownership and grants are supplied explicitly after restore. Restore uses a single transaction and leaves target cutover to the operator.

```sh
python deploy/database_archive.py restore "$BACKUP_DIRECTORY" \
  --host recovery-db.example.invalid --port 5432 --user campusdorm_restore \
  --database restore_campusdorm_20261217t1000z --system-id "$TARGET_SYSTEM_ID"
```

4. Recover the matching release and keys. Review migration state with `showmigrations --plan` and `migrate --check`. Compare protected baseline counts and fingerprints if available. Check constraints, ownership, sequence state, campus and building scope, exact beds, holds, active assignments, transfer lineage and audit data. Run `ANALYZE` after restore and check representative plans. Reapply the runtime role grants and test access as that role.
5. Start only WSGI and verify readiness. With authorized synthetic accounts or approved institutional test identities, confirm sign-in, role isolation, a housing read and protected import artifact access. Credential delivery requires the matching Fernet key, ownership, reauthentication and expiration checks. Keep live secret values and artifact contents out of verification logs.
6. Run `inspect_operations`. For a partially processed batch, check owner authority, reviewed plan and committed row outcomes, then use `process_profile_imports --batch <uuid>` only for a confirmed recoverable batch. Reconcile ambiguous runs and manual changes before enabling the general worker. Review what deadlines elapsed during the outage, run the maintenance services and recheck state. Retain the previous DB offline for investigation and authorize the final cutover separately.
7. A failed or interrupted restore remains isolated. Confirm the restore session has exited and its transaction rolled back. A network loss near commit can leave the operator uncertain. Inspect schema and migration state and use a new empty target for a retry. Preserve the previous target for evidence until disposal is approved.

See the PostgreSQL client documentation for custom archives and the lock implications of a single-transaction restore. [pg_dump](https://www.postgresql.org/docs/18/app-pgdump.html) · [pg_restore](https://www.postgresql.org/docs/18/app-pgrestore.html)

## Lightweight local demonstration backup

For the fictional development database, choose a protected directory with sufficient space and keep a small custom-format dump rather than a full cluster copy. Verify host, port, database and role before running these commands. PostgreSQL prompts for the password. The following example uses PowerShell and the installed PostgreSQL 18 binaries.

```powershell
$pg = 'C:\Program Files\PostgreSQL\18\bin'
& "$pg\psql.exe" -h 127.0.0.1 -p 5432 -U dms_user -d dorm_system_rebuild -c "SELECT current_database(), inet_server_addr(), inet_server_port(), current_user"
& "$pg\pg_dump.exe" -h 127.0.0.1 -p 5432 -U dms_user -Fc -Z 6 -f dorm_system_rebuild.dump dorm_system_rebuild
& "$pg\pg_restore.exe" --list dorm_system_rebuild.dump
Get-FileHash dorm_system_rebuild.dump -Algorithm SHA256
```

For a recovery rehearsal, obtain explicit owner authorization and create a fresh named restore database after checking the server and available storage. Inspect the archive identity, date and checksum first. Connect to that new target with `pg_restore --exit-on-error --single-transaction --no-owner --no-privileges` and explicit host, port, user and database arguments. Validate the restored records and migrations before any cutover. Do not use `--clean` or invoke Django test teardown to manage application databases. See the production procedure above for protected institutional data.

Example restore rehearsal after authorization, where the explicit destination is newly provisioned and empty:

```powershell
& "$pg\psql.exe" -h 127.0.0.1 -p 5432 -U dms_user -d postgres -c "SELECT datname FROM pg_database WHERE datname = 'dorm_system_restore_review'"
# Continue only if no row is returned and this exact new target is approved.
& "$pg\createdb.exe" -h 127.0.0.1 -p 5432 -U dms_user dorm_system_restore_review
& "$pg\psql.exe" -h 127.0.0.1 -p 5432 -U dms_user -d dorm_system_restore_review -c "SELECT current_database(), inet_server_addr(), inet_server_port(), current_user"
& "$pg\pg_restore.exe" -h 127.0.0.1 -p 5432 -U dms_user -d dorm_system_restore_review --exit-on-error --single-transaction --no-owner --no-privileges dorm_system_rebuild.dump
```
