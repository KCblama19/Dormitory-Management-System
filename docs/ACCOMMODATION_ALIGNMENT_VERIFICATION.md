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
