# Accommodation alignment verification

## Checkpoint scope

Base 08c227b9daaff9d3fb352e3e6d043fcb46fcfde6, branch feature/accommodation-architecture-alignment. This checkpoint introduces the additive building placement schema, a read-only historical conflict preflight and optional building authorization during campus placement creation. It is an intermediate A1 checkpoint.

## PostgreSQL evidence

| Check | Result |
| --- | --- |
| Baseline manage.py test | 1,333 passed in 567.822 seconds. Started before schema or service changes. The working directory was shared during this run. |
| Fresh schema and migration reversal | Fresh unique test database had zero building placements. Reversed profiles.0009 to 0008, reapplied 0009 and ran preflight successfully. |
| Focused tests | 37 passed in 4.212 seconds, including existing campus placement creation coverage and new authority, operational-building, overlap and migration tests. |
| Historical replay | Two open annual campus records remained field-for-field identical across upgrade. Preflight flagged the conflict and no building authority was inferred. |
| Configured local database | Read-only preflight found one student with multiple active primary enrollments and two with overlapping campus histories. Counts can overlap. No migration applied to this database. |
| Django validation | System check passed. makemigrations --check --dry-run detected no drift. |

## Migration and authority

Migration profiles.0009_student_building_placement creates one table. Each row protects references to its campus placement, building and authorizing user and stores its dates and reason. An open interval has no end date. The database rejects nonpositive intervals and two open records for one campus placement. The service serializes writes on the student and checks for overlapping authorizations across campus placements. Global administrators can authorize buildings through the campus placement form. An invalid building authorization rolls back the associated campus creation. Institutional placement creates no bed commitment.

Read-only preflight is available through manage.py check_placement_history. A nonzero result requires reviewing the original enrollment, program, campus and transfer evidence before imposing continuous uniqueness on existing rows. Never choose the latest annual row automatically. Reversing 0009 drops its new table, so rollback after real authorizations requires a verified backup and restoration plan.

## Earlier checkpoint limitations

Continuous enrollment progression, effective campus selectors, independent provisioning/readiness, import preview/apply, independent building change/end, scoped placement display, downstream eligibility enforcement, campus-local boundary and concurrency tests, the complete lifecycle replay and actual browser verification remain open. The prior operational paths still use their original year and campus rules. No claim of complete A0 or A1 acceptance or deployability is made.

## Fixed-source baseline and focused replay

A full Git archive of d52f1e5, extracted outside the working tree, passed 1,337 PostgreSQL tests in 527.407 seconds. The archive was kept fixed throughout. This includes four tests added after the original 1,333-test baseline and establishes a repeatable starting point. The earlier shared-working-directory run retains its limitation.

At 06bb67e the read-only report and authenticated synthetic reconciliation tests covered stale evidence, repeated confirmation, unchanged historical rows and denial to students. Seven focused tests passed in 5.807 seconds. Under subsequent A1 changes, 57 focused tests passed in 43.204 seconds across placement, review, booking, allocation and physical lifecycle suites. The regression that expected rejection solely for an arrival in the next academic year now asserts successful booking under continuing placement.

## A1 integration checkpoint

Starting source was `fe0ee9a0f496577cfc08f0233112b69f4b782f63` plus the owner’s local changes. This checkpoint preserves continuous enrollment and institutional placement, validates explicit building authorization during import preview and execution, rejects stale reviewed references, and retains campus-only and identity-only onboarding. The dashboard now gates accommodation search on effective, compatible building authorization. Booking and allocation recheck effective building authorization for the planned date under the existing service locks. Rollover coverage verifies that a live reservation and checked-in occupancy survive reporting-year changes.

| Check | Result |
| --- | --- |
| A1.6.1 import preparation | 38 passed on fresh PostgreSQL through profiles.0016. |
| Import and provisioning suites, first pass | 363 run, eight failures. Corrected explicit-building and admission fixtures and fixed closed-record handling. |
| Corrected import, provisioning and legacy replay focus | 96 passed, including stale building policy, synthetic legacy backfill and conflicting reference rejection. |
| First integrated PostgreSQL run | 1,372 run, seven failures and eight errors. Addressed the dashboard gate and updated coverage that assumed yearly renewal, campus-only readiness or overlapping fixture intervals. |
| Downstream focus | 142 run, two errors from obsolete lookup cases. Updated coverage to assert readiness without enrollment and rejection without building authorization. |
| Second integrated PostgreSQL run | 1,371 of 1,372 passed. One catalog concurrency test received an operational error without the expected PostgreSQL lock-timeout SQLSTATE `55P03`. The test passed in the first integrated run. A test-process-only password hasher reduced runtime. |
| Catalog lock rerun | All seven passed on fresh PostgreSQL with the normal configured password hasher. |
| Final integrated PostgreSQL run | All 1,372 passed in 605.447 seconds on a fresh database through profiles.0016. Django’s `DiscoverRunner` ran the complete suite with a faster password hasher scoped to that test process. |
| Browser rendering | Reviewed fictional admin and student profiles and the import preview in headless Chrome at 1280 and 390 pixels with scripts omitted. All six layouts fit without document-level horizontal overflow. Server-side workflow tests cover the import actions. |
| Django checks | `manage.py check` passed. `makemigrations --check --dry-run` reported no changes. |

Application cutover still requires administrator decisions for the three earlier historical pairs. A2 owns exact-bed booking and the availability versus configured-position discrepancy. A3 owns removal of legacy strategy gating and the per-operation Automatic, Recommended and Manual selection workflows. A4 owns cross-building and cross-campus coordination and revalidation at actual campus-local check-in. The application database remains at its original migration state.

## A2 exact-bed booking

Started from `5b08b226cb993e43e171012f000e78e9c8e97a55` on `feature/accommodation-architecture-alignment`. Students choose beds in their dated authorized building. An organizer reviews and signs one bed per roommate before invitations. The final acceptance either holds the exact set or closes a booking whose selected beds became unavailable. The configured-position query shared with floor inventory and assignment choices controls discovery, selection and final validation. The dashboard includes compatible future authorization.

Scoped approval consumes the holds and creates exact reservations in one transaction. Booking-origin allocation members supply assignment provenance. The Automatic field on new booking-origin records records automatic fulfillment after human approval. Existing administrative strategy workflows and historical strategy values retain their meaning. Physical check-in is a later operation. Legacy preparation and confirmation bookmarks lead to restricted reconciliation for historical records.

| Acceptance | Coverage |
| --- | --- |
| T06, T07, T23 | Dated authorized building, forged room/period/bed, restricted and out-of-position inventory, exact solo hold, all strategy values, approved reservation and check-in. |
| T08, T09, T10, T16 | Signed distinct group mapping, roster change, consent and decline, competing commitments, concurrent solo requests and approval/withdrawal, rollback on the second reservation, retry, roles and assignment origin. |
| T20, T22, T25 | Required year on period creation, campus-local/DST and timestamp boundaries, synthetic upgrade and aggregate preflight, legacy approval/reconciliation and pending group cancellation, repeated expiry. |
| T24 | Existing CampusDorm forms, canonical tickets, right-hand drawer and bottom-right feedback. See browser evidence below. |

A3 T11–T15, A4 T17–T19 and T01 integrated lifecycle remain deferred. Preserve the A1 catalog concurrency observation about intermittent missing SQLSTATE `55P03`. The earlier A1 placement cutover blockers still apply.

### A2 test evidence

- Focused PostgreSQL checks used isolated Django test databases. The first 26-test assignment run exposed a deferred approval fixture. The first 88-test booking, assignment, accommodation and dashboard run found an out-of-position fixture lookup, an old dashboard expectation for deferred approval, and a race assertion that did not account for explicit group invalidation. The corrected 10-test selection passed in 35.105 seconds, including the migration reversal and forward replay, assignment provenance, physical check-in and separate-connection contention.
- The browser smoke used a Django static live server and headless Chrome on a separate fresh PostgreSQL test database. Real sign-ins covered two booking students, a roommate and a scoped manager. At 1440 CSS pixels a solo submission produced the selected hold. With JavaScript assets blocked at 320 CSS pixels the group form accepted native choices, reviewed the exact mapping, sent invitations and fit the client width. The roommate used the canonical details and accepted Bed 1. At 1440 and 390 CSS pixels the manager opened the right drawer, dismissed it with Escape and approved both requests in a Manual-configured building. Feedback appeared at bottom right. Postconditions found two fulfilled requests and three reserved beds matching the original participant choices. The smoke passed in 31.850 seconds. It did not cover a complete keyboard-only or screen-reader session, every viewport, or real legacy records.
- `manage.py check`, `node --check static/js/booking-summary.js`, `node --check static/js/record-drawer.js` and `git diff --check` passed.
- The first integrated run passed 1,379 of 1,380 tests in 656.247 seconds. The catalog year-deletion test reported an undefined booking-period classification column. The original replay followed by the catalog suite passed all eight tests in isolation with the normal hasher. The replay now encloses both directions in a PostgreSQL transaction that restores the starting schema even on failure. Period writes use the academic catalog's shared year-reference lock, and the rollover test checks a classified period across a current-year switch.
- The corrected replay, cross-year and local window tests, and all seven catalog lock tests passed together on fresh PostgreSQL with the normal hasher. The 10-test run completed in 61.993 seconds.
- The second integrated run discovered 1,380 tests and ran 1,356 in 677.772 seconds. Windows PostgreSQL loopback error `10048` prevented department test class setup, and the catalog year-deletion test again received PostgreSQL `UndefinedColumn`. The department guard passed alone. The schema replay is now invoked explicitly in its own disposable database so regression cases run on a single migrated schema. Default coverage includes a classified period protecting its academic year from deletion.
- `apps.bookings.migration_checks` passed in 4.256 seconds on its own fresh PostgreSQL database. The separate 40-test booking and catalog run passed 39 cases, including all catalog tests, and exposed an overlength fixture label in the new protection test. The corrected year-reference test and seven catalog tests then passed together in 21.940 seconds on fresh PostgreSQL.
- The third integrated run over IPv6 ran 1,380 tests in 525.333 seconds. The same catalog failure identified an overly broad migration dependency. The existing A1 tests roll Profiles back to `0013` and restore only Profiles, so Django had reversed `bookings.0002` without reapplying it. The booking migration now depends on `profiles.0001`, which introduced the referenced academic-year table. The replay returned to normal discovery and asserts that the Profiles rollback plan leaves A2 applied. All 16 booking replay, placement upgrade, history review and catalog tests passed together in 69.699 seconds. Django reported no migration drift.
- Final integrated regression passed all 1,381 tests in 232.861 seconds. The command was `venv/Scripts/python.exe manage.py test --settings=a2_checkpoint_test_settings --parallel 3 --noinput` with temporary settings for fresh PostgreSQL databases over IPv6 loopback and MD5 hashing only in test processes. Django's system check passed. The temporary settings were removed after the test databases were destroyed.

## A3 administrative allocation

Started from `1a12d9aea5cf81b176fc08096f469821b636f485` on `feature/accommodation-architecture-alignment`. **New allocation** uses a shared dated roster and schedule for Automatic, Recommended and Manual in every operational building. Earlier entry bookmarks open the same workspace with their method selected.

- **T11–T12.** The building editor no longer exposes the historical strategy. The same building can reserve system-selected beds, save an exact recommendation and reserve a manual selection. Tests cover scoped staff, forged Automatic selections, unavailable inventory, agreed partial groups and pending-member withdrawal.
- **T13–T15.** Recommendations rank compatible exact mappings by members accommodated, then floor and operational capacity preferences. Preview leaves housing records untouched. Staff save proposals and managers or global administrators can reserve explicitly. Tests exercise stale selections, signed approval, manual revision, holds, dated roster scope, more than 100 candidates and exact identifiers with leading zeros.
- The initial 27-test allocation and building run passed. The 102-test A3 integration and migration compatibility selection passed its booking replay, Profiles rollback and catalog concurrency checks. One new rollback test hooked the wrong write and failed to raise the injected exception. The corrected allocation workflow selection passed all 13 tests, including rollback after the first reservation and before the second. Separate PostgreSQL contention tests covered simultaneous operations on one student and one available bed.
- Django reported no system issues or migration drift. Focused runs used fresh PostgreSQL databases over IPv6 loopback with MD5 password hashing in the test process only.
- The authenticated Chrome smoke passed in 26.815 seconds on a separate Django static live server and fresh PostgreSQL database. At 1280 CSS pixels staff chose a ranked two-student recommendation. At 390 pixels with JavaScript assets blocked, staff prepared a manual individual proposal and executed Automatic. A manager approved both staff proposals and directly reserved a separate manual selection. The checked workspaces fit both widths. Five reservations matched the reviewed mappings and preserved method provenance. This smoke covered the milestone workflows and measured horizontal fit. Full assistive-technology acceptance remains in V10.
- The full PostgreSQL regression passed all 1,386 tests in 180.251 seconds with three isolated workers. The command was `venv/Scripts/python.exe manage.py test --settings=a3_checkpoint_test_settings --parallel 3 --noinput`. Django destroyed the test databases. The temporary test settings and browser harness were removed.
- The shared form supports groups of up to 50 students, using the existing manual-selection limit. Candidate pages show up to 50 students and inventory pages up to eight rooms.

## A4 coordinated housing lifecycle

Started from `9502b8d1b429f8841e56bf0f4d961cb07c3eb68a` on `feature/accommodation-architecture-alignment`.

- **T01.** A fresh-database test provisions an admitted student, approves eligibility, records campus and building placement, claims the account and signs in, books an exact bed, approves the hold, checks in and verifies checkout. The workflow completes without an enrollment record.
- **T17–T19.** Arrival revalidates effective authorization on the actual campus-local date and keeps invalid reservations intact. The placement page links to open reservations, proposals, transfers and bookings, including awaiting group consent. Scoped operators see a mismatch on occupied assignments, and verified departure remains available. Transfer tests cover same-building, same-campus and cross-campus moves, exact reservations, stale plans, same-day and differing local dates, concurrency, cancellation, expiry and rollback after the source write.
- **T16, T23 and T25.** Tests check contention for the exact destination, configured bed positions, transfer-owned reservation integrity and repeatable deadline processing. The A2 booking replay and Profiles rollback/catalog checks also ran. The earlier exact booking regression now checks in on the date its fixture's authorization starts.
- The Pass 1 and Pass 2 PostgreSQL selections each passed 26 tests. A broader 137-test selection exposed two fixture issues. The fresh-account and A2 actual-arrival cases then passed together in 6.895 seconds with the configured hasher. The first parallel integrated run exposed older expectations that campus edits could proceed with an open reservation. The corrected tests preserve the reservation on refusal and require explicit cancellation before proceeding. The focused profile rerun passed 114 tests in 13.071 seconds.
- Authenticated Chrome passed in 17.740 seconds at 1280 and 390 pixels. Admin, student, staff and manager exercised placement blocking, actual arrival, same-building request/approval/cancellation, cross-campus completion, same-campus completion with JavaScript assets blocked, foreign inventory scope and checkout. PostgreSQL postconditions verified source and destination assignments and the campus/building intervals. Full keyboard, assistive-technology and reference comparison remain in V10.
- Django system and migration drift checks and `git diff --check` passed. The three A1 history pairs, unclassified periods and unresolved legacy bookings remain cutover obligations. The transfer date limitations and migration rehearsal are recorded in the migration report. Phase 13 remains deferred.
- The final integrated PostgreSQL regression passed all 1,400 tests in 175.630 seconds. The command was `venv/Scripts/python.exe manage.py test --settings=a4_full_test_settings --parallel 3 --noinput`. It used fresh test databases over IPv6 loopback and MD5 password hashing only in test processes. Django destroyed the final test databases. Temporary verification settings and the browser harness were removed.

## A5.1 accommodation independence

Focused and full disposable PostgreSQL runs passed 197 and 1,413 tests, respectively. Django system checks, migration drift and Git whitespace checks passed. The baseline upgrade preserved existing academic and housing data. Authenticated Chrome confirmed ordinary provisioning, receipt delivery and building authorization with academic fields omitted. [A5.1 acceptance and file inventory](A5_1_ACCOMMODATION_INDEPENDENCE_ACCEPTANCE.md)
