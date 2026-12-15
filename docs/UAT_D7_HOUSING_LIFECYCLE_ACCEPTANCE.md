# UAT-D7 housing lifecycle acceptance

Baseline `e92333c2609cbbea4ac1aea9ce2351e48716a3d4` on `feature/production-readiness`.

## Delivered

- Assignment queues, current residences and student profiles open authorized assignment previews in the shared native right-side drawer. Contextual lifecycle actions use the same drawer and the existing canonical form routes. Bound validation errors remain in the active drawer, and the direct pages work without JavaScript. Successful queue actions return to the local assignment directory with the original query.
- Assignment details show structured campus, building, floor, room and bed information, with current status, planned and actual events, open requests, and expandable history. Transfer review compares the source stay and proposed or reserved destination.
- Transfer initiation offers campus, building, floor and room filters and an exact-bed choice from the existing compatible destination selector. The service still revalidates the chosen bed and any institutional placement authorization. Check-in requires explicit confirmation of physical arrival, with the existing separate early-arrival approval.
- The established policies, service transactions, CSRF enforcement, historical audit records, booking and allocation provenance, and physical occupancy rules remain in effect. No migration or dependency changes were needed.
- The historical activation report is recorded as unconfirmed and unreproduced. The investigation and regression evidence are retained. The owner reports no recurrence. Reopen on reproducible behavior or new evidence.

## Verification

- Focused PostgreSQL run passed 79 tests across `apps.assignments` and `apps.profiles.tests.test_profile_import_workflow`. The full suite passed 1,460 tests in 432.533 seconds, including migration and rollback coverage. The full run used two disposable worker databases and process-local MD5 test hashing.
- Django system checks passed. The migration drift check reported no changes. JavaScript syntax and Git whitespace checks passed.
- Authenticated Chrome exercised assignment preview, Enter, Tab, Escape, focus restoration, early-arrival validation and confirmation, filtered queue return, checkout approval, transfer approval, transfer completion, transfer cancellation, and reservation cancellation with scripting disabled. Captures at 1440, 1024, 768, 390 and 320 CSS pixels passed the document-width check. Before captures use the D6 assignment templates with the same fictional fixture.
- Browser database assertions verified the reserved bed became occupied on arrival, the cancelled reservation released its bed, confirmed checkout released occupancy and retained institutional authorization, transfer completion occupied the exact destination and released the source at the same timestamp, and cancellation released the destination while the original stay remained occupied. The automated lifecycle suite verifies the intermediate destination reservation with source occupancy retained, rejected actions and authorization failures, duplicate submissions, and transfer contention.

Evidence is under `C:/Users/abrah/.codex/visualizations/2026/12/15/01a27bb0-6e67-7d23-bb8a-f08edfcb5e5e/dorm-d7/screenshots/` in its `before` and `after` subdirectories.

The full suite covers additional routes and role boundaries beyond the sampled browser flows. Screen-reader testing and owner visual acceptance are pending. The keyboard and responsive checks support the sampled workflows.

## Changed files

- Assignment views and forms in `apps/assignments/`, assignment templates in `templates/assignments/`, and the profile housing summary at `templates/profiles/students/includes/accommodation.html`.
- `static/css/components.css` and `static/js/record-drawer.js`.
- `apps/assignments/tests.py` and `apps/profiles/tests/test_profile_import_workflow.py`.
- The D6 checkpoint, UAT-S1 incident report, and Phase 13 readiness documents.
