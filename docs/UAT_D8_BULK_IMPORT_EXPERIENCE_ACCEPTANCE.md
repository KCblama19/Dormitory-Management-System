# UAT-D8 bulk import experience acceptance

Baseline `ba5e5d8fa35fa65d20485e83f09110757139f9fb` on `feature/production-readiness`.

## Delivered

- The student directory and import history start at roster upload. The standard 11-column template is unchanged. The upload starts in create-only mode and the administrator can choose another existing operation or adjust defaults before reviewing. Recognized column mappings can be inspected or edited, and a workbook with multiple worksheets keeps the native sheet selector.
- Matching uses the bounded parser and the existing reference rules. Exact unambiguous location values proceed directly to review. The matching screens show original labels, affected row counts and recognized references. Building labels are matched within each resolved campus, with choices restricted to active, compatible records. Unresolved rows stay subject to the same import validation.
- The owned, expiring upload retains the worksheet, source columns, and canonical selections during correction. Changing upload, worksheet, columns, or relevant options invalidates the affected selections and any earlier preview. Validation builds a fresh review through the existing service and configuration digest. Confirmation or cancellation clears the retained upload.
- Review uses the planner's actual valid, invalid, duplicate, and planned-action data. It shows resolved locations and row errors, and provides a native correction and cancellation path. Processing continues through the existing worker, with queued, importing, completed and needs-attention states and recorded row counts. Credential reauthentication and protected reports use the existing routes and checks.

## Verification

- The focused PostgreSQL suite passed all 338 tests in 80.980 seconds, covering student and staff import, legacy mappings, both forms of ambiguity, scoped and forged references, expiring drafts, changed selection and stale review, duplicate and invalid rows, asynchronous processing, worker failures, and protected delivery. PostgreSQL test runs used process-local MD5 password hashing.
- The final integrated PostgreSQL regression passed all 1,463 tests in 442.750 seconds with two disposable worker databases, including migration and rollback coverage. Django system checks, the migration drift check, JavaScript syntax checks, and Git whitespace checks passed.
- Authenticated Chrome exercised standard CSV upload, recognized columns, campus matching, returning to the column step, separate building selection for the same source label across two campuses, keyboard focus, forged-choice validation, queued status, an Importing 1 of 2 checkpoint after one persisted worker step, and completed status after the existing worker finished. A fresh replay completed the whole flow with application scripting disabled. A separate browser upload verified duplicate errors and Needs attention without an available confirmation action.
- Before-and-after captures cover 1440, 1024, 768, 390 and 320 CSS pixels. The browser asserted that the sampled pages did not overflow the document width. Before captures use the D7 configuration template.
- PostgreSQL verified that the two confirmed synthetic rows created exactly two students and two campus and building authorizations with the reviewed canonical IDs and available protected receipts. No enrollment or new campus or building records were created. The duplicate-only validation created no profiles. Automated assertions also verified that preview created no accounts, enrollments or placements, and that a superseded review could not be confirmed.

Screenshots are under `C:/Users/abrah/.codex/visualizations/2026/12/15/01a27bb0-6e67-7d23-bb8a-f08edfcb5e5e/dorm-d8/screenshots/` in the `before`, `after`, and `native` directories.

## Changed files

- Import workflow and reference matching in `apps/profiles/bulk_import/views.py`, `location_matching.py`, `references.py` and `planner.py`, with routes in `apps/profiles/urls.py`.
- Import templates in `templates/profiles/imports/` and the student directory entry in `templates/profiles/students/list.html`.
- Regression cases in `apps/profiles/tests/test_profile_import_workflow.py`.

## Remaining acceptance

Owner visual acceptance and screen-reader testing remain pending. The browser exercise used CSV. Worksheet and worker failure and resume cases are covered by the PostgreSQL tests. The existing resume command remains an operator workflow. Managed workers, service health and monitoring remain in P13.4. No schema or dependency change was needed.
