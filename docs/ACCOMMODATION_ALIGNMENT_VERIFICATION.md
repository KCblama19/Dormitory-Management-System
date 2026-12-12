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

## Pending acceptance

Continuous enrollment progression, effective campus selectors, independent provisioning/readiness, import preview/apply, independent building change/end, scoped placement display, downstream eligibility enforcement, campus-local boundary and concurrency tests, the complete lifecycle replay and actual browser verification remain open. The prior operational paths still use their original year and campus rules. No claim of complete A0 or A1 acceptance or deployability is made.

## Fixed-source baseline and focused replay

A full Git archive of d52f1e5, extracted outside the working tree, passed 1,337 PostgreSQL tests in 527.407 seconds. The archive was kept fixed throughout. This includes four tests added after the original 1,333-test baseline and establishes a repeatable starting point. The earlier shared-working-directory run retains its limitation.

At 06bb67e the read-only report and authenticated synthetic reconciliation tests covered stale evidence, repeated confirmation, unchanged historical rows and denial to students. Seven focused tests passed in 5.807 seconds. Under subsequent A1 changes, 57 focused tests passed in 43.204 seconds across placement, review, booking, allocation and physical lifecycle suites. The regression that expected rejection solely for an arrival in the next academic year now asserts successful booking under continuing placement. Broader verification is pending.
