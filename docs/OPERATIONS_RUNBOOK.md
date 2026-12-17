# CampusDorm operations runbook

## Processes and configuration

Run PostgreSQL, a supervised Django WSGI server, one or more profile import workers, and a scheduler. Keep PostgreSQL on a private network or loopback. The WSGI server, workers and scheduler share the database and load the same release and secrets. PostgreSQL supplies the queue, lock coordination and shared authentication budgets. Commands holding session advisory locks need direct connections or session-mode pooling.

Set these through the host's protected secret and configuration mechanism. Use the existing development `.env` only on the local development machine.

| Variables | Value |
| --- | --- |
| `DJANGO_ENVIRONMENT`, `DJANGO_SECRET_KEY`, `DJANGO_ALLOWED_HOSTS` | Set `production`, a strong generated secret and a comma-separated list of exact hostnames. All application processes need the same secret. |
| `DJANGO_CSRF_TRUSTED_ORIGINS` | Exact HTTPS origins where required. |
| `DB_NAME`, `DB_USER`, `DB_PASSWORD`, `DB_HOST`, `DB_PORT` | PostgreSQL connection. Use a separate migration role and restrict the runtime role as described in the [security acceptance](P13_1_SECURITY_CONFIGURATION_ACCEPTANCE.md). |
| `DB_SSLMODE`, `DB_SSLROOTCERT` | Default `verify-full`. Supply the root certificate when required. `disable` is accepted for loopback. |
| `DJANGO_TRUST_PROXY_HTTPS` | Enable only when the application is reachable exclusively through a trusted ingress that overwrites the HTTPS forwarding header. |
| `DJANGO_HSTS_SECONDS`, `DJANGO_HSTS_INCLUDE_SUBDOMAINS`, `DJANGO_HSTS_PRELOAD` | Coordinate with ingress and the institution before enabling HSTS subdomains or preload. |
| `AUTH_THROTTLE_TRUSTED_PROXIES` | Optional comma-separated exact IP addresses of direct trusted peers. Each must strip the incoming `X-Real-IP` and write the validated client IP. With the setting empty, the application uses the immediate peer. |
| `PROFILE_IMPORT_CREDENTIAL_KEY` | Existing Fernet key shared by web and worker processes. Protect it and coordinate rotation with pending credential delivery. |
| `PROFILE_IMPORT_UPLOAD_TTL_MINUTES`, `PROFILE_IMPORT_PREVIEW_TTL_HOURS`, `PROFILE_IMPORT_DELIVERY_TTL_HOURS`, `PROFILE_IMPORT_REPORT_TTL_HOURS` | Existing defaults are 30 minutes, 24 hours, 24 hours and 24 hours respectively. |
| `PROFILE_IMPORT_STALL_MINUTES` | Defaults to 15 minutes without a committed row. The import detail and diagnostic count flag stale processing at this threshold. |

Use the pinned Python requirements, apply release migrations with the migration identity, and run `collectstatic --noinput`. Serve the collected static directory from the same HTTPS origin with the font MIME types and original file bytes. Confirm readiness before enabling traffic. P13.5 covers host selection, TLS, release rollout, backups and restore rehearsal.

## Windows development

Run the web server and worker in separate PowerShell terminals from the repository. Use the existing development configuration for routine local work and the benchmark settings with a disposable cluster for failure testing.

```powershell
.\venv\Scripts\python.exe manage.py runserver
.\venv\Scripts\python.exe manage.py process_profile_imports --continuous
.\venv\Scripts\python.exe manage.py inspect_operations
.\venv\Scripts\python.exe manage.py run_operational_maintenance housing
.\venv\Scripts\python.exe manage.py run_operational_maintenance private-artifacts
.\venv\Scripts\python.exe manage.py run_operational_maintenance sessions
Invoke-RestMethod http://127.0.0.1:8000/health/live/
Invoke-RestMethod http://127.0.0.1:8000/health/ready/
```

The one-off `process_profile_imports` drains recoverable work and exits. Ctrl+C stops a continuous worker after its current row transaction. Enforced process termination rolls back any uncommitted row. Previously committed rows stay complete. For recurring development checks, Windows Task Scheduler can run the three one-off maintenance commands with the repository as the starting directory and the appropriate development configuration.

## Example Linux service manager

The following systemd example assumes a selected WSGI server has been installed on the production host. Gunicorn is illustrative and is outside the application requirements. Give services a dedicated account and a protected environment file. Keep WSGI bound privately behind TLS ingress.

```ini
# campusdorm-web.service
[Unit]
Description=CampusDorm web
After=network-online.target

[Service]
User=campusdorm
WorkingDirectory=/opt/campusdorm
EnvironmentFile=/etc/campusdorm/environment
ExecStart=/opt/campusdorm/venv/bin/gunicorn --bind 127.0.0.1:8000 --workers 2 config.wsgi:application
Restart=on-failure
TimeoutStopSec=45
```

```ini
# campusdorm-import.service
[Unit]
Description=CampusDorm import worker
After=network-online.target

[Service]
User=campusdorm
WorkingDirectory=/opt/campusdorm
EnvironmentFile=/etc/campusdorm/environment
ExecStart=/opt/campusdorm/venv/bin/python manage.py process_profile_imports --continuous --row-quantum 25
Restart=on-failure
RestartSec=10
RestartPreventExitStatus=2
TimeoutStopSec=120
```

```ini
# campusdorm-maintenance@.service
[Service]
Type=oneshot
User=campusdorm
WorkingDirectory=/opt/campusdorm
EnvironmentFile=/etc/campusdorm/environment
ExecStart=/opt/campusdorm/venv/bin/python manage.py run_operational_maintenance %i
TimeoutStartSec=900
```

```ini
# campusdorm-housing.timer
[Timer]
OnCalendar=*-*-* *:0/2:00
Persistent=true
Unit=campusdorm-maintenance@housing.service

[Install]
WantedBy=timers.target
```

Create corresponding timers for `private-artifacts` at `*-*-* *:00/15:00` and `sessions` at `daily`, with matching `Unit=` lines. Start the web and worker services and enable the timers with `systemctl`. Use `systemctl stop campusdorm-import` for a controlled stop and `systemctl restart campusdorm-import` after correcting a configuration problem. In a release restart, stop admissions through ingress and stop the worker before a schema change. Use the database's own service manager and monitor its storage and backup jobs separately.

| Cadence | Maintenance effect |
| --- | --- |
| Every two minutes | Expire booking applications, pending group booking consent and associated holds that pass their recorded deadline. Mark overdue arrivals and expire reservations or approved transfer destinations after applicable campus-local grace. |
| Every fifteen minutes | Expire unconfirmed import drafts and previews, purge expired private payloads and terminal credential envelopes, and clear expired authentication budgets. Workers' active artifacts are retained. Their receipt availability still uses the credential expiration time. |
| Daily | Clear expired Django database sessions. |

The housing services recheck status and deadlines under their existing locks. A missed interval can be replayed by starting its service after recovery. Repeated runs preserve already applied outcomes. The scheduler uses a PostgreSQL lock per task to skip overlaps. Student roommate rosters have no separate invitation timer. Transfer consent without an approved reservation keeps its existing review behavior. No schedule initiates checkout or a physical transfer.

## Health, logs and alerting

- Probe `/health/live/` for a process response and `/health/ready/` for application database connectivity. Use HTTPS and an ingress-side probe timeout. Readiness returns HTTP 503 with a generic body on database failure. Probe workers through heartbeats and queue progress, and schedulers through task outcomes.
- Read JSON events through the service log collector, for example `journalctl -u campusdorm-web -u campusdorm-import`. The supplied WSGI example uses Django request telemetry rather than an unrestricted HTTP access log. Configure ingress logs to omit query strings, request bodies, credentials and cookies. Use named route, severity and outcome for aggregation and the response `X-Request-ID` for individual investigations.
- PostgreSQL logging is configured on the database host. Keep SQL statement and parameter logging off for the runtime identity. Before release, check the database and collector with a synthetic failing import and verify no row values appear. Set terse error detail where supported and restrict access to raw database logs. [PostgreSQL logging controls](https://www.postgresql.org/docs/18/runtime-config-logging.html)
- Aggregate `http_request` events for rate, latency and 5xx counts. Use `import_job_progress`, `import_job_finalized`, `import_job_interrupted` and `import_worker_sweep` for durations, failures and worker activity. Run `inspect_operations` periodically through a private operator account for queue depth, oldest confirmed job, active processing and terminal failures. Job IDs and request IDs are correlation fields, not metric labels.
- Alert on sustained readiness failure or increases in 5xx responses, a worker heartbeat gap with pending jobs, queued work exceeding the operational target, stale processing, repeated authority pauses, worker exit code 2, a missed maintenance interval, maintenance errors or a PostgreSQL storage warning. Tune thresholds to the deployed workload. A host log shipper or an existing monitoring platform can consume the JSON and private command output.

## Recovery and authentication incidents

1. Use `inspect_operations`, the authorized import detail view and the worker logs to establish whether the batch was queued, has committed some rows, completed with row errors or needs review. Logs keep operational identifiers and omit file contents, credentials and exception messages. Domain audit records remain separate.
2. For database disruption, check the database service, network, storage, role and TLS from the host. Confirm readiness and that the import worker can reconnect. It backs off transient failures to at most 60 seconds between retries. Only the current row may have rolled back. A timed-out acknowledgement is reconciled by the committed rows and counters.
3. For authority pauses, confirm the original reviewing administrator's current status with the authorized institutional owner. The worker does not adopt another administrator or a modified review. If authority cannot be restored, reconcile completed rows and put the remaining work through a new authorized review. Preserve the original batch and audit history.
4. For exit code 2, resolve the key or application failure before starting the worker. Use `process_profile_imports --batch <uuid>` to resume the existing reviewed batch after verifying its counters and evidence. If the review is inconsistent or a new policy decision is required, escalate to the operator responsible for institutional data and reconcile existing records before any new import. Never reset row outcomes manually to make a retry run.
5. Investigate HTTP 429 by named route, measured rate and ingress proxy configuration. Budgets are shared across web processes and expire 15 minutes after the first attempt. Per-source limits are 240 login POSTs, or 120 for admin login and each activation step. Per-identifier or claim-account and source limits are 16, 12 for temporary credentials and 15 for identity and password setup. IPv6 uses a /64 and IPv4 uses the address. The existing five-attempt DOB session limit also applies. Requests never place a global lock on an account. A database error fails closed with 503. Campus NAT sizing and distributed attack controls need ingress validation. Institutional recovery remains the password recovery path.

The import worker creates credentials only in the row commit and stores encrypted delivery envelopes. Reauthentication and ownership still govern access. The delivery TTL applies to the encrypted envelope. The existing claim policy governs the account credential through claim, restriction and reissue. A time limit on unclaimed issued passwords would require an institutional policy decision. Files downloaded by an administrator and backups need the institution's existing handling controls. Permanent batch metadata and audit trail retention require owner policy. This runbook schedules existing application expiration contracts and removal of expired operational counters.
