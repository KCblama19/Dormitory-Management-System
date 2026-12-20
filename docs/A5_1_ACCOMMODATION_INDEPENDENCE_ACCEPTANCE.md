# A5.1 accommodation independence acceptance

Baseline `5777536678bb4a7adecdeefe9079b230ac367d23` on `feature/production-readiness`. The A5.1 checkpoint is the commit introducing this report. [A5 architecture and source inventory](A5_ACCOMMODATION_FIRST_ARCHITECTURE.md)

## Behavior

- Individual student provisioning starts at Accepted and Eligible. The administrator can choose either status explicitly, add campus placement and a building authorization using real choices and an effective date, or provision identity alone. Building authorization requires a reason. The transaction includes any selected placement, so failures leave no partial identity. The credential receipt retains its private, no-store delivery and the account remains unclaimed.
- Campus creation and ordinary and coordinated cross-campus moves accept an optional academic year. A supplied classification must be active. The source retains its recorded year, dates, arrival and review evidence. Institutional changes respect open commitments. A coordinated move applies placement and occupancy only at physical completion.
- Missing enrollment renders a neutral empty state. The full lifecycle test exercises provisioning, account activation, exact-bed booking, reservation, check-in and checkout with an unclassified placement and no enrollment. Booking-period creation still requires its own classification. Separate tests cover administrative allocation and coordinated transfer.
- CSV/XLSX column and payload contracts remain compatible. Campus-only creation and update rows may omit the year. Enrollment still requires its year and actual start date. Update-only imports preserve omitted profile and account states, including eligibility and restrictions. Historical review can include a null source classification while preserving existing decision evidence and signed stale-review checks.

## Migration and verification

`profiles.0017` has no data migration. An isolated PostgreSQL upgrade from the A5 baseline schema compared the seeded academic years, enrollment, campus placement, building authorization, checked-in assignment and classified booking-period rows before and after the change. Every row matched. The migration report explains rollback after unclassified rows exist. [Alignment migration report](ACCOMMODATION_ALIGNMENT_MIGRATION.md)

Verification used fictional records and disposable loopback PostgreSQL 18.6. The test runner used MD5 hashing through temporary test settings. The configured database and the three owner-preserved databases received no connections.

- An early migration-generation command fell through to the configured database settings after isolated environment setup failed. Its connection attempt timed out before any SQL ran. Subsequent database verification checked the loopback role, port and data directory before migrations, fixtures or tests.
- The final focused PostgreSQL run on Django 5.2.20 and psycopg 3.3.9 passed 197 tests, including five production-settings tests and the prior history-review migration scenarios. Django's system check and migration drift check passed.
- The first full run surfaced an obsolete assertion that an inactive classification hid the transfer action. The test now requires the action to remain available and still checks that administrators can end the placement.
- The final full PostgreSQL regression passed all 1,413 tests in 204.901 seconds with `manage.py test --parallel 4 --noinput` and the pinned dependencies. Django created the base database and four worker copies and removed them after the run. The existing booking and coordinated transfer migration and rollback tests passed. Git whitespace checks passed.
- Headless Chrome on the pinned runtime authenticated as a global administrator and submitted the standalone provisioning form with an explicit campus, building, effective date and reason. It verified the Accepted and Eligible defaults, absence of academic input, the no-store unclaimed receipt, the neutral enrollment empty state and the building authorization page. The database confirmed the resulting unclaimed account, unclassified placement and explicit building authorization, with zero bookings or physical assignments for the new student. The browser run blocked CDN assets, so it verifies the functional flow with local app assets.

## Files changed

| Area | Files |
| --- | --- |
| Provisioning | `apps/profiles/provisioning/service.py`, `apps/profiles/student/forms/student_profile_forms.py`, `templates/profiles/students/provision_fields.html` |
| Campus placement and review | `apps/profiles/migrations/0017_optional_campus_placement_academic_year.py`, `apps/profiles/student/models/campus_assignment.py`, `apps/profiles/student/forms/campus_assignment_forms.py`, `apps/profiles/student/services/campus_assignment_service.py`, `apps/profiles/student/services/history_review_service.py`, `apps/profiles/views/student/campus_assignment_views.py`, `templates/profiles/campus_assignments/{create,detail,list,transfer}.html`, `templates/profiles/students/includes/campus_history.html`, `templates/profiles/academic_year/history_review.html` |
| Coordinated housing transfer | `apps/assignments/forms.py`, `apps/assignments/services/transfer_placement.py` |
| Import compatibility | `apps/profiles/bulk_import/{forms,academic_updates,readiness}.py` |
| Regression coverage | `apps/assignments/tests.py`, `apps/bookings/tests.py`, `apps/profiles/tests/test_{campus_assignment_creation,campus_assignment_end,campus_assignment_transfer,history_review,profile_import_academic_updates,student_provisioning}.py` |
| Reports | `docs/A5_ACCOMMODATION_FIRST_ARCHITECTURE.md`, `docs/A5_1_ACCOMMODATION_INDEPENDENCE_ACCEPTANCE.md`, `docs/ACCOMMODATION_ALIGNMENT_{MIGRATION,VERIFICATION}.md` |

## Remaining checkpoints

A5.2 owns the new standard roster template, reference resolution and university context. A5.3 owns partial academic references, catalog import and privacy review. Classified booking-period creation remains an independent scheduling requirement for owner review. Existing legacy reconciliation and P13 deployment obligations carry forward, including the P13.3 race between authority revalidation and a concurrent privilege change.
