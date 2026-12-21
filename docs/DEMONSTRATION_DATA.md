# Fictional CampusDorm demonstration

## Provision a fresh local demo

Use a dedicated empty PostgreSQL development database with migrations applied and an explicit loopback connection (127.0.0.1). Confirm that DB_NAME and the actual connected database identify your demo. Choose a fictional password for the seeded accounts.

PowerShell:

~~~powershell
$env:DMS_DEMO_PASSWORD = '<chosen fictional password>'
python manage.py provision_demo --database-name campusdorm_demo
Remove-Item Env:DMS_DEMO_PASSWORD
~~~

On Linux/macOS, export DMS_DEMO_PASSWORD in your shell, run the same management command, then unset the variable. Replace campusdorm_demo with the configured dedicated database name. The management command refuses production settings or mismatched target identity. The university marker D11DEMO makes repeat invocation a no-op. It does not rebase dates.

The seed includes two campuses, two halls, four floors, sixteen rooms, twenty-eight beds, a global administrator, three building operators, six students, scoped placements, reserved and checked-in beds, a booking hold, allocation proposal, checkout and transfer requests, notifications and audit records.

Sign in using the [fictional account identifiers](DEMONSTRATION_ACCOUNTS.md) and the password you chose. Reception dates reflect campus-local provisioning time. Create a fresh isolated demo database for a replay.

For the separate recovery/worker research fixture and presentation sequence see [demonstration guide](DEMONSTRATION_GUIDE.md).

## Isolated test cluster

The test settings are specifically configured for a separate PostgreSQL instance at 127.0.0.1:55483, login campusdorm_test, with the synthetic password in [config/isolated_test_settings.py](../config/isolated_test_settings.py). Use PostgreSQL initdb and pg_ctl to initialize and start a dedicated cluster in a new, empty data directory. Confirm the chosen port is free, configure loopback-only listening and SCRAM authentication, and verify the server identity before proceeding. Grant the isolated role permission to create databases within this test instance. Create the independent campusdorm_isolated database for interactive browser previews if desired.

~~~bash
python manage.py test apps.accounts.tests.test_dashboard apps.assignments.test_reception --settings=config.isolated_test_settings --noinput
python manage.py test --settings=config.isolated_test_settings --noinput
~~~

The guarded backend and test runner require the registered test target test_campusdorm_isolated. Tests run serially and use test-only MD5 password hashing. The development or deployed application database must be on a separate instance. Keep the isolated test cluster free of private institutional data.
