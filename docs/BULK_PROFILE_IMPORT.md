# Bulk profile import operations

## Setup

Use the configured Python environment and PostgreSQL described in [installation](../README.md#getting-started).

Generate a dedicated Fernet key and store it privately as `PROFILE_IMPORT_CREDENTIAL_KEY`. The application and worker need the same key. For local development, the project reads the ignored `.env` file. Keep the key out of Git, logs, command arguments, and shared terminal transcripts. The following puts a new key in the environment for child processes of this PowerShell session.

```powershell
$env:PROFILE_IMPORT_CREDENTIAL_KEY = .\venv\Scripts\python.exe -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

A missing or invalid key pauses credential-producing rows before any institutional writes. This deployment uses one active Fernet key. Before rotating it, allow outstanding credential envelopes to expire or finish delivery. Old receipts become inaccessible after rotation. Use individual credential reissue if a recipient still needs a password.

Use HTTPS and Django production security settings for deployment. Set `DJANGO_DEBUG=false` and configure `DJANGO_ALLOWED_HOSTS` for the deployment. Keep roster and receipt request bodies out of access logs, tracing tools, and error capture. Set the reverse proxy body limit for the upload endpoint to approximately 10 MiB plus 64 KiB for multipart overhead. Django also limits uploaded file bytes, and the import parser independently enforces its roster limits. Reverse proxies should reject oversized or unbounded request bodies before forwarding them to Django. Validation runs in the preview request. Allow sufficient upstream time for large rosters or split them into smaller imports.

## Administrator workflow

1. Sign in as an active global administrator. Open **People > Bulk imports**, or use **Bulk import** from the Students or Staff directory.
2. Choose the import kind and operation, set any creation-only defaults, and select the accommodation readiness target date for student readiness imports. Readiness checks accepted admission, housing eligibility, supported gender, nationality, effective campus/building placement and compatibility for the target date. Optional academic references and enrollment are managed separately. Availability of rooms, actual bed commitments and booking periods are evaluated by housing services.
3. Use the built-in CSV or XLSX template. Upload a UTF-8 CSV (with or without BOM) or XLSX file. Select the worksheet in Excel files, then review the column mapping. Format institutional IDs as text before entering them in Excel.
4. Review row actions, readiness, and errors. Confirm the displayed revision. When invalid rows exist, explicitly approve processing the valid rows. To change source data or mapping after preview, cancel the preview and upload a corrected roster in a new import.
5. Run the worker or wait for the scheduled run. Refresh the results page. Use the summary and correction CSVs to fix and resubmit failed or invalid rows. Import CSV identifier columns as text in spreadsheet software. Formula-like text is escaped in downloadable files, so review those values before resubmitting.
6. Re-enter your administrator password to get the credentials file while delivery is available. Distribute each password privately to its intended recipient. The recipient completes the normal account claim with their institutional ID, temporary password, and date of birth. A local copy of a downloaded receipt cannot be recalled. For unavailable credentials, use the profile's individual reissue workflow.

Use the downloadable templates for the supported column list and preferred reference codes. The source parser allows up to 10 MiB per file, 64 MiB expanded XLSX, 512 archive members, 5,000 nonempty data rows, 10,001 scanned rows or lines, 128 columns, and 4,096 characters per cell. Catalog entries must already exist. Actual arrival timestamps must be ISO text when supplied.

## Worker and recovery

```powershell
.\venv\Scripts\python.exe manage.py process_profile_imports
.\venv\Scripts\python.exe manage.py cleanup_profile_imports
```

The one-shot worker drains queued and interrupted batches and exits. Run the supervised worker with `--continuous` for regular operation, or schedule one-shot runs. Schedule private-artifact cleanup separately. See [operations](OPERATIONS_RUNBOOK.md) for supervision and retry behavior.

The worker locks the confirmer, batch, row, institutional identifier, and relevant identity and catalog records. It recomputes the row under those locks and checks it against the stored plan. PostgreSQL constraints and the existing domain services remain authoritative. Each committed row includes its profile and academic effects, any encrypted credential, the outcome, and counters. Restarting after interruption resumes valid rows. A changed row is recorded as failed and can be resubmitted independently. A database or configuration interruption preserves recovery data. Fix the reported condition before rerunning the worker. If the confirmer loses administrative authority, that batch pauses while other authorized batches can continue. Resume the paused batch only after the same confirmer legitimately regains authority.

## Retention

All settings accept integer durations. Review operational requirements before changing them.

| Setting | Default | Applies to |
| --- | ---: | --- |
| `PROFILE_IMPORT_UPLOAD_TTL_MINUTES` | 30 | Private upload and configuration before mapping |
| `PROFILE_IMPORT_PREVIEW_TTL_HOURS` | 24 | Unconfirmed batches from staging |
| `PROFILE_IMPORT_REPORT_TTL_HOURS` | 24 | Terminal correction, report, and review data from completion |
| `PROFILE_IMPORT_DELIVERY_TTL_HOURS` | 24 | Encrypted delivery from issuance |

The original upload is held privately in PostgreSQL between upload and mapping and deleted after staging. Django may spool multipart requests to its private temporary directory during parsing. Keep this directory outside public media and static roots. Cleanup deletes expired original uploads and credential envelopes and clears detailed row payloads from cancelled, expired, and eligible terminal batches. It preserves history metadata and active worker recovery input. Logical deletion does not erase PostgreSQL WAL, replicas, or backups. Delivery expiration does not expire the actual password. Claiming, reissue, and current account restrictions affect credential eligibility. Downloads record administrator, batch, time, and row count.

Only the owner can act on a batch, see private rows, or retrieve its reports or credentials. Other active global administrators can see status, counts, and timestamps in history. The existing legacy import commands and individual provisioning entry points remain available.

## Verification coverage

| Area | Coverage |
| --- | --- |
| Persistent validation | Source and plan round trips, invalid and mixed rosters, duplicate handling, stale previews, validation rollback |
| Confirmation and worker | Revision replay, partial approval, concurrent confirmation and execution, revoked confirmer, stale identities, atomic rollback and retry |
| Credential delivery | Missing/invalid key, transactional envelope, owner-only and CSRF checks, reauthentication, audit, claim and reissue invalidation |
| Administrator workflow | CSV student and multi-worksheet XLSX staff journeys, building defaults, results, account claim and ordinary login |
| Lifecycle and reporting | Upload boundary, safe CSV cells, privacy, terminal cleanup, queued input retention, bulk academic additions preserving housing |

Historical import observations used local PostgreSQL, fictional student data and the existing password hasher. Parse, stage, and validation took 2.22 seconds for 100 rows, 21.68 seconds for 1,000 rows, and 108.04 seconds for 5,000 rows. Confirming and creating 100 new student accounts took 237.55 seconds while other verification jobs were running. Execution at 1,000 and 5,000 rows was not measured.
