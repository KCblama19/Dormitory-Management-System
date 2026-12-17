# P13.5 recovery evaluation

Use PostgreSQL 18 tools, the pinned application dependencies and an isolated, password-protected, loopback cluster on a nondefault port. Create distinct source, destination and optional fault databases from template0. Names for the benchmark are `p135_<unique>`, `restore_p135_<unique>` and `restore_p135_fault_<unique>`. The fault case requires a synthetic PostgreSQL superuser and can terminate its deliberately paused restore session. These privileges are for the disposable cluster.

Set the variables from [the production template](../../deploy/production.env.example) in the operator session. Override the following with the actual disposable values. Example commands use Bash and PostgreSQL clients on PATH.

```sh
export DJANGO_ENVIRONMENT=production DJANGO_ALLOWED_HOSTS=recovery.example.test
export DJANGO_TRUST_PROXY_HTTPS=true AUTH_THROTTLE_TRUSTED_PROXIES=127.0.0.1
export DB_NAME=p135_source_example DB_USER=p135_operator DB_HOST=127.0.0.1 DB_PORT=55638 DB_SSLMODE=disable
# Export DB_PASSWORD from the disposable cluster's password source.
export DJANGO_SECRET_KEY="$(python -c 'import secrets; print(secrets.token_urlsafe(64))')"
export PROFILE_IMPORT_CREDENTIAL_KEY="$(python -c 'from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())')"
# Set DJANGO_STATIC_ROOT to an empty absolute path outside the checkout.
# Set PGPASSFILE to the private password file and SYSTEM_ID from the operator's cluster record.
# Set ARCHIVE_ROOT to a new private directory on the chosen backup volume.
createdb -h "$DB_HOST" -p "$DB_PORT" -U "$DB_USER" -T template0 "$DB_NAME"
createdb -h "$DB_HOST" -p "$DB_PORT" -U "$DB_USER" -T template0 restore_p135_target_example
createdb -h "$DB_HOST" -p "$DB_PORT" -U "$DB_USER" -T template0 restore_p135_fault_example

python manage.py migrate --plan
python manage.py migrate --noinput
python manage.py collectstatic --noinput
python deploy/verify_static.py "$DJANGO_STATIC_ROOT"
python -m benchmarks.p13_5.evaluate seed --size 8
python -m benchmarks.p13_5.evaluate snapshot > source.json

umask 077
mkdir -m 700 "$ARCHIVE_ROOT"
python deploy/database_archive.py backup "$ARCHIVE_ROOT" --host "$DB_HOST" --port "$DB_PORT" \
  --user "$DB_USER" --database "$DB_NAME" --system-id "$SYSTEM_ID" --sslmode disable \
  --release "$(git rev-parse HEAD)"
# Set BACKUP to the directory printed by the archive command.
python deploy/database_archive.py verify "$BACKUP"
python deploy/database_archive.py restore "$BACKUP" --host "$DB_HOST" --port "$DB_PORT" \
  --user "$DB_USER" --database restore_p135_target_example --system-id "$SYSTEM_ID" --sslmode disable

export DB_NAME=restore_p135_target_example
python manage.py migrate --check
python -m benchmarks.p13_5.evaluate snapshot > restored.json
cmp source.json restored.json
python -m benchmarks.p13_5.evaluate startup
python -m benchmarks.p13_5.evaluate verify
python -m benchmarks.p13_5.evaluate worker-proof
python -m benchmarks.p13_5.failures "$BACKUP" restore_p135_fault_example
```

Set `PGPASSFILE` for libpq and keep the same generated application keys for seed and restore verification. Compare snapshots before authenticated verification changes sessions and throttle counters. Review archive size and times in the backup manifest and capture the restore and startup output. The activation proof consumes a synthetic temporary credential in process and reports only its outcome. Repeat with a fresh source and target and a different `--size` for a second condition. Stop isolated services and retain any databases privately until disposal is authorized.
