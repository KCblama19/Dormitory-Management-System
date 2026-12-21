# Testing and verification

CampusDorm uses Django unit, service, request and transaction tests. The PostgreSQL suite exercises database-enforced uniqueness and interval constraints, independent database connections, row locking, stale proposals, permission changes and rollback. Browser checks complement the automated suite by exercising role-specific routes, responsive workspaces and interactive controls.

## Isolated PostgreSQL test cluster

The [dedicated test settings](../config/isolated_test_settings.py) use a separate PostgreSQL instance at 127.0.0.1:55483, role campusdorm_test, with the synthetic password defined in those settings. Use PostgreSQL initdb and pg_ctl to initialize and start a dedicated cluster in a new empty data directory. Confirm the port is free, configure loopback-only listening and SCRAM authentication, and verify the server identity. Grant the isolated role permission to create databases in that instance. Create the separate campusdorm_isolated database if interactive browser previews are needed.

The guarded backend and test runner accept the registered test target test_campusdorm_isolated and reject other targets. The tests run serially with the test-only MD5 password hasher. Keep the application and test instances separate and use fictional data.

From the configured Python environment:

~~~bash
python manage.py test apps.accounts.tests.test_dashboard apps.assignments.test_reception --settings=config.isolated_test_settings --noinput
python manage.py test --settings=config.isolated_test_settings --noinput
python manage.py check --settings=config.isolated_test_settings
python manage.py makemigrations --check --dry-run --settings=config.isolated_test_settings
~~~

The migration drift check requires a reachable database to verify applied migration history. The dedicated benchmark settings and historical procedures are described separately in the [research evidence index](research/CAMPUSDORM_RESEARCH_EVIDENCE_INDEX.md).

## Requirements, implementation and verification

| Requirement | Implementation | Verification scope |
| --- | --- | --- |
| Institutional identity and account claiming | [Accounts](../apps/accounts/), [Profiles](../apps/profiles/) | Claim credentials, birth date verification, provisioned identities, account restriction, unauthorized access and credential reissue tests. |
| Scoped institution and accommodation hierarchy | [University](../apps/university/), [Accommodation](../apps/accommodations/) | Hierarchy edits, capacity limits, scoped filters, location selection and inventory generation. |
| Continuous placement, separate admission and housing eligibility | [Campus placement](../apps/profiles/student/models/campus_assignment.py), [building placement](../apps/profiles/student/models/building_placement.py), [placement tests](../apps/profiles/tests/test_building_placement.py) | Effective date boundaries, overlaps, stale decisions and authorized placements; optional academic reference and formal enrollment. |
| Exact-bed booking and group consent | [Bookings](../apps/bookings/) | Period schedule and timezone, forged identifiers, unanimous consent, review mappings, holds, rejection, withdrawal, expiry and competing claims. |
| Three administrative allocation methods and role scope | [Allocation service](../apps/assignments/services/allocation_service.py), [policies](../apps/core/policies/) | Eligible roster and sorted inventory, Automatic execution, reviewed Recommended/Manual mapping, partial group outcomes, stale/revoked authority. |
| Reservation and physical lifecycle | [Assignments](../apps/assignments/), [reception tests](../apps/assignments/test_reception.py) | Early arrival approval, deadline/grace, cancellation, extension, checkout, eligibility review, direct, bulk and group transfers, source/destination history. |
| Transaction integrity | [Lock helpers](../apps/core/db/locking.py), [performance study](research/CAMPUSDORM_PERFORMANCE_EVALUATION.md#contention-and-controlled-failures) | Competing exact-bed, group, allocation and transfer races; injected rollback; concurrent authority changes. |
| Import processing and protected artifacts | [Import implementation](../apps/profiles/bulk_import/), [workflow tests](../apps/profiles/tests/test_profile_import_workflow.py) | Preview/confirmation revision, stale rows, concurrent worker, restart, key validity, credential ownership and audit, retention. |
| Audit, notification and reporting | [Audit](../apps/core/audit/), [notifications](../apps/notifications/), [reports](../apps/reports/) | Role-specific access and audience, deduplication, permitted report scope and export. |
| Security and deployment configuration | [Security settings tests](../config/test_security_settings.py), [operations tests](../config/test_operations.py) | Production validation, correct proxy trust, shared authentication budgets, generic readiness failure, protected logs and scheduler overlap. |
| Keyboard and responsive workflows | [Architecture accessibility conventions](SYSTEM_ARCHITECTURE.md#client-interface-and-accessibility) | Sampled directories, row links, focus return, date entry, booking mapping, drawers, forms, semantic states and narrow layouts. Manual spoken and saved-password coverage remains incomplete. |
| Backup and recovery | [Backup tooling](../deploy/database_archive.py), [recovery study](research/CAMPUSDORM_RECOVERABILITY_EVALUATION.md) | Verified native archive, isolated restore, source/target fingerprints, resumed worker and protected credential access. |

## Historical verification results

The following results identify the actual implementation and environment exercised at each point. No full regression has been executed for the final publication revision.

| Checkpoint | Environment and result |
| --- | --- |
| P13.3-R, selector intervention published in 4593557 | PostgreSQL 18.6, ordinary JIT/nested-loop settings, 15-second benchmark statement timeout and test-only MD5 hashing. 1,497 tests passed in 600.447 s; 52 focused tests passed in 93.309 s; 35 repeated races/rollback cases passed in 89.067 s. |
| P13.3 authority concurrency prerequisite, 58d281f | A focused 43-test replay passed with reduced disposable-cluster memory and connection limits after an initial 101-test run encountered three PostgreSQL memory errors. |
| P13.4, 95eba4d | 34 focused tests passed in 43.763 s; final 1,504-test PostgreSQL 18.6 run passed in 376.456 s, using three disposable test processes, ordinary JIT/nested loops, MD5 test hashing, tblib and a 60-second statement timeout. An earlier run exposed 11 persisted-actor fixture errors; 16 affected service tests passed on replay. |
| P13.5, 7815107 | 10 focused tests passed in 41.559 s and 1,504 tests passed in 524.697 s on PostgreSQL 18.6 with three test processes, ordinary planner settings, 60-second timeout and MD5 test hashing. An earlier run encountered two static-root fixture errors. |
| P13.6, based on 7815107 | 11 and 216 focused tests passed in 32.501 s and 286.075 s. Full 1,504-test suite passed in 509.564 s with two test processes, PostgreSQL 18.6, ordinary JIT/nested loops, 60-second timeout and test-only MD5 hashing. Earlier disposable-cluster attempts had memory allocation failures. |
| D11.10, working checkpoint based on 74cfc90; implementation report committed in 01c16af | Full regression executed **1,562 tests in 1,128.126 s, with one error and one failure (1,560 passing)**. A focused rerun passed **32 tests in 79.036 s** after the dashboard fixture correction. The full run included uncommitted frontend edits. |

D11.10 used an isolated PostgreSQL 18.6 cluster, test-only MD5 password hashing and disabled fsync on the disposable cluster. The error involved a dashboard fixture missing the required IANA campus timezone. The fixture was corrected. The failure concerned a changed disabled-account badge in a pre-existing frontend edit. No subsequent clean full run has been independently verified for Main or the publication revision.

The original D11.10 logs are preserved with the following SHA-256 fingerprints:

- Full regression: `A2898CB498AE3947CD2A4F78A7EDA9C769F35D2A2065016051A8CFEDD53FF508`
- Focused rerun: `8AA5C567181E001AD42C37D5A046CCF4C44C91F0F4E184A8E2313AE03C3D5EC1`

## Browser and configuration evidence

P13.6 sampled administrator, manager, staff and student dashboards in headless Chrome 159 at 1440, 1024, 768 and 390 CSS pixels. Separate authenticated sessions followed booking detail or queue links. Liveness and readiness returned HTTP 200, 21 distinct same-origin static responses were observed, Bootstrap 5.3.3 loaded, WOFF2 returned HTTP 200 and zero external HTTP(S) asset responses were observed. This used the development working tree, including frontend edits. Prior verification also covered exact-ID search, pagination, selection bounded to 50 students and representative keyboard interactions.

The same P13.6 checkpoint passed Django system and production configuration checks with synthetic settings, 63 migrations on fresh demo databases, no model drift, collection of 161 static files, verification of 151 manifest entries and ten pinned vendor hashes, and syntax checking of all 17 tracked JavaScript assets. These are historical observations for that environment. Bootstrap 5.3.3, Bootstrap Icons 1.11.3 and bundled Popper 2.11.8 are served locally, with their vendor notices retained.

Manual accessibility verification remains incomplete. Representative spoken screen-reader checking should cover landmarks and labels, invalid-form errors, drawer/dialog initial and returning focus, table header association and announced booking/allocation steps or changes. Verify legitimate saved-password/autofill behavior with fictional identities in an isolated browser profile. Existing fresh-profile results and accessibility trees do not establish spoken output or saved-password behavior across configurations.

The [release status](RELEASE_READINESS_DECISION.md) lists institutional release blockers; the [research evidence index](research/CAMPUSDORM_RESEARCH_EVIDENCE_INDEX.md) provides reproducible experimental evidence.
