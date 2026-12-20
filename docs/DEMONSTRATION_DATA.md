# Fictional CampusDorm demonstration

The management command provisions a single fictional Cedar Valley University demonstration in a transaction. The marker university D11DEMO makes a repeated invocation a no-op. A failed invocation rolls back the complete dataset. It does not rebase dates or overwrite previously provisioned demonstration records.

## Provision

For the rebuilt local development database, run from the repository:

```powershell
$env:DMS_DEMO_PASSWORD = '<chosen fictional password>'
.\venv\Scripts\python.exe manage.py provision_demo --database-name dorm_system_rebuild
Remove-Item Env:DMS_DEMO_PASSWORD
```

Use the password documented in [Demonstration accounts](DEMONSTRATION_ACCOUNTS.md) for the already provisioned dataset. Choose a fresh fictional password when provisioning a fresh database. The command validates its configured target and actual PostgreSQL connection, and refuses production settings.

The demo includes two campuses, two halls, four floors, sixteen rooms, twenty-eight beds with twin and accessible-single configurations, a global administrator, three building operators, six students, campus and building placements, checked-in and reserved beds, an exact-bed booking hold, an allocation proposal, pending checkout and transfer requests, and service-generated notifications and audit records. Report pages query these actual records. No report exports are persisted.

The reception desk shows the seeded arrivals and departures on the campus-local day of provisioning. Later lifecycle activity can naturally change these counts.

## Isolated test cluster

The application database is on localhost port 5432. The test cluster uses localhost port 55483 and a role that exists only in that separate instance. For this workstation the cluster directory is:

`C:\Users\abrah\.codex\visualizations\2026\12\20\01a293d6-a899-7c51-ab32-ae9ec0b32c24\d1110-isolated-pg`

Use PostgreSQL 18 binaries `initdb` and `pg_ctl` to provision a new dedicated cluster if needed. Confirm the chosen directory is absent and port 55483 is free before initialization. Initialize with role `campusdorm_test`, SCRAM authentication and the fictional test password `disposable-test-only`, set listen address 127.0.0.1 and port 55483. Use modest shared buffers and connection limits (24 MB and 20 connections were used here). Never point this configuration at port 5432.

```powershell
.\venv\Scripts\python.exe manage.py test apps.accounts.tests.test_dashboard apps.assignments.test_reception --settings=config.isolated_test_settings --noinput
.\venv\Scripts\python.exe manage.py test --settings=config.isolated_test_settings --noinput
```

Django creates and tears down only `test_campusdorm_isolated` on this cluster. The default test runner and database backend reject any other target before a test database can be created or destroyed. Confirm the live server identity as well as the configured name before any administrative operation. The test settings use dedicated credentials, test-only MD5 password hashing and no production environment values. The permanent isolated browser database `campusdorm_isolated` is maintained separately from the automatic test database.

For browser verification, create `campusdorm_isolated` only in the isolated cluster, migrate it, and run:

```powershell
$env:DMS_DEMO_PASSWORD = '<chosen fictional password>'
.\venv\Scripts\python.exe manage.py provision_demo --database-name campusdorm_isolated --settings=config.isolated_test_settings
Remove-Item Env:DMS_DEMO_PASSWORD
.\venv\Scripts\python.exe manage.py runserver 127.0.0.1:8769 --settings=config.isolated_test_settings --noreload
```

The surviving incident preview database `test_d1110_browser_a7eb7a22` on port 5432 is preserved.
