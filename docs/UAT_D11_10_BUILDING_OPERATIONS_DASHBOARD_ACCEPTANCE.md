# UAT-D11.10 — Building operations dashboard acceptance

**Checkpoint:** feature/production-readiness, baseline 74cfc90d3420b3d7d0e69c2bcbfe297a0d23407a. The incident described below was remediated with owner authorization. Resumed verification is recorded in the final section.

## Implementation

The manager dashboard has four scoped inventory and approval metrics, five decision cards, floor inventory and today's reception schedule beside quick actions and notifications, and an operational follow-up panel. Staff have resident, arrival, departure and availability metrics, five authorized navigation actions, reception tabs, operational follow-up, floor inventory, notifications and an occupancy breakdown. The shared compact room card uses the resolved configuration name and its existing available-bed count. Its numbered bed tiles, state legend and detail links use the existing inventory components.

The implementation reuses countable_inventory, inventory_counts, bed_inventory, bed_state, BED_LEGEND, the bounded floor_workspace selector, assignments_visible_to, filter_assignment_work, the reception queue_data selector, role policies, notification preview, metric partial and existing canonical routes. Reception totals use the campus-local day; transfer status counts use same-building source and destination scope. Transfer review and completion links lead to the existing open-transfer queue. Legacy queue links and previews remain available when populated.

## Changed files

- apps/accounts/admin_dashboard.py
- apps/accounts/dashboard.py
- apps/accounts/tests/test_dashboard.py
- static/css/workspace.css (dashboard rules appended alongside pre-existing owner work)
- templates/accommodation/inventory_room_grid.html
- templates/accounts/dashboard/bed_inventory.html
- templates/accounts/dashboard/booking_queues.html
- templates/accounts/dashboard/floor_workspace.html
- templates/accounts/dashboard/operation_cards.html
- templates/accounts/dashboard/operations.html
- templates/accounts/dashboard/operations_reception.html
- templates/accounts/dashboard/staff_metrics.html
- docs/UAT_D11_10_BUILDING_OPERATIONS_DASHBOARD_ACCEPTANCE.md

No schema changes or dependencies were introduced. Existing owner edits are present.

## Verification

- Focused PostgreSQL dashboard and reception suite: 30 passed in 34.898 seconds, including role permissions, foreign floor selection, room overrides, quick-action destinations and reception date-filter parity. Earlier isolated dashboard run: 17 passed.
- Django system checks passed. Migration drift check reported no changes detected with the database connection available. Git diff --check passed.
- Real in-app browser against a loopback fictional fixture: both roles inspected at 1440 and 390 CSS pixels with no page-wide horizontal overflow observed. Verified manager checkout count (1), staff arrival and departure counts (1 each), two floor tabs, resolved single-room override and the six semantic bed states. A separate building showed zero decision counts and empty arrival and departure tabs.
- The bed link retained its canonical destination and drawer attribute. The attempted browser drawer inspection did not show its populated content, so successful drawer interaction remains unverified. The staff occupancy panel was subsequently made more compact and explicit and was covered by the focused test run, but its final visual presentation was not re-inspected.
- Full PostgreSQL regression deferred as permitted by the checkpoint. No production-release conclusion.

## Critical database incident and recovery status

After the successful isolated regression and browser inspection, the temporary browser database remained after interrupting the local preview server. During attempted cleanup, the assistant invoked Django's destroy_test_db method with the temporary database name as its old_database_name argument. Django instead used the configured connection's current database name as the deletion target.

A subsequent read-only query of pg_database confirmed that the configured application database is absent and the temporary browser database test_d1110_browser_a7eb7a22 is still present. This is an unintended deletion of the configured application database. The assistant notified the owner immediately. No restore or database recreation has been attempted. A filename-only search of the project, Downloads and Documents found no identifiable CampusDorm SQL, dump or backup archive. The existing recovery procedure is docs/BACKUP_AND_RESTORE_RUNBOOK.md. Recovery must be authorized by the owner and use a verified backup or snapshot if available.

At the time of the incident the checkpoint was blocked and all code changes remained uncommitted. No push was performed.

## Owner-authorized remediation

The owner confirmed that the missing database contained disposable fictional development and verification data and authorized reconstruction. The original incident command was `connection.creation.destroy_test_db('test_d1110_browser_a7eb7a22', verbosity=1)`. The positional argument was Django's old_database_name, so the method removed its current connection database, `dorm_system_rebuild` on PostgreSQL 18.6 at 127.0.0.1:5432. The preview database survived.

On the verified application instance, only the absent `dorm_system_rebuild` database was created, and all existing migrations applied. The `.env` file was preserved. A read-only catalog check after provisioning confirmed `dorm_system`, `dorm_system_uat`, `dorm_system_rebuild` and `test_d1110_browser_a7eb7a22` exist. The dedicated test role is absent on port 5432.

The new `provision_demo` command provisions fictional records atomically using the existing institutional, identity, claiming, inventory, booking, allocation and housing lifecycle services. Both the rebuilt development database and the isolated browser database were populated. Repeated invocations retained existing data. Verified development totals are 10 users, 28 beds, three assignments, 26 notifications and 83 audit records. Reports use the existing queries over these records. See DEMONSTRATION_DATA.md and DEMONSTRATION_ACCOUNTS.md.

A new loopback-only PostgreSQL cluster on port 55483 uses dedicated credentials. Its test runner and guarded PostgreSQL backend refuse test database creation or destruction outside an explicitly registered isolated target, including the accidental application-database teardown path. Parallel clones are disabled. Benchmark settings retain explicitly isolated registered test names. The backup runbook includes lightweight compressed dumps and recovery guidance.

## Resumed verification

- Rebuilt development database: system check passed and migration drift reported no changes. The idempotent demonstration command exited successfully on repeat.
- Dedicated isolated cluster: all 30 focused dashboard and reception tests passed in 101.647 seconds. Two database-guard unit tests passed separately.
- Authenticated browser: manager and staff signed in through the real login form with fictional accounts. At 1440 and 390 CSS pixels the page had no horizontal overflow. Manager saw 14 physical beds, two occupied, ten available, and four actionable approvals. Floor switching showed the accessible-single configuration. The bed inspection drawer loaded the bed identifier, configuration, inventory state and management link. Staff saw two residents, one arrival, one departure and ten available beds. The departure tab showed the expected resident and the final occupancy breakdown rendered correctly. The mobile floor switch worked. The earlier empty-state browser checks are recorded above.
- Full PostgreSQL regression on the isolated cluster ran 1,562 tests in 1,128.126 seconds, with 1,560 passing, one error and one failure. The dashboard error was an existing fixture that created North Campus without its required IANA timezone. The fixture now supplies its campus timezone, preserving the production campus-local deadline semantics. The student directory failure was caused by the pre-existing owner edits changing the disabled-account badge from the older Active / Authentication disabled presentation to Disabled. Those owner template changes remain unstaged, and the unrelated test is retained. This result is not a clean full-suite pass.

The final focused rerun passed all 32 dashboard, reception and database-guard tests in 79.036 seconds after the fixture correction. The complete regression was run against the separate PostgreSQL instance with test-only MD5 password hashing and disposable-cluster fsync disabled for performance. The earlier interrupted run's result could not be recovered, so only the persistent rerun log is used as evidence.

Final milestone verification is complete for the dashboard and database-remediation scope. The full-suite result retains one known owner-working-tree presentation mismatch after the dashboard fixture correction and focused rerun. The full suite was not rerun a third time. The owner’s unrelated template, CSS and JavaScript changes remain outside the milestone commit. No production release is implied.

Evidence files in the task visualization directory:

- d1110-final-regression.log — complete 1,562-test run.
- d1110-final-focused.log — final successful 32-test run.
