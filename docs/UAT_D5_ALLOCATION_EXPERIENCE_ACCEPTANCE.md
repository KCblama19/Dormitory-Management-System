# UAT-D5 administrative allocation experience

Baseline `993096539c1993b743e46541c52461141919c6f3` on `feature/production-readiness`. Owner visual acceptance is pending.

## Experience

The administrative workspace has three stages. Students uses a fixed building for scoped staff and the existing disambiguated building labels for global administrators. The dated roster accepts name and institutional ID searches, supports profile preselection, and has 50 candidates per page. The selected list can span pages and searches, with a total, individual removal and clear selection. Schedule errors and navigation back preserve the selections. A changed building or arrival can make individual selections unavailable, and those selections remain visible for correction.

Accommodation presents Automatic, Recommended and Manual. Automatic chooses compatible beds when the actor confirms. Recommended presents ranked exact alternatives with the existing one-hour signed token. Manual uses one compatible room, available bed buttons, a student list and a selection count. Native per-student selects bind the same Django mapping fields when JavaScript is unavailable. Changing rooms explicitly clears mappings. Changing methods with a saved mapping requires clearing that mapping. Partial allocation retains explicit consent and shows which students remain pending in exact reviews.

Review shows campus, building, roster, method and schedule. Authorized Automatic confirmation reserves suitable beds. Managers and global administrators can reserve the exact beds shown on the review. Ordinary staff submit their exact proposal for approval. Request details prioritize outcomes, students, beds and schedule. Audit information is available under Request history and notes, and booking-origin records retain the originating booking link and workflow.

## State, scope and integrity

The workspace carries the bounded roster and current inputs through CSRF-protected native forms. The roster travels with the form and needs neither browser storage nor a draft table. A signed marker identifies the visible roster when Select all on this page is submitted. The server checks that the marker belongs to the actor and the same building and arrival, then checks the marked students against current eligibility. Every continuation and final POST validates the selected identifiers against the dated, scoped candidate query. The 50-student maximum is independent of pagination.

The guided exact review signs the actor, building, dated roster, method and bed mapping displayed in Review. A changed or expired review requires another deliberate review. The canonical services still enforce scope, compatible rooms, commitment exclusions, stale selections, partial consent, capacity and atomic reservation creation. Preview and navigation perform no housing writes.

The proposal drawer uses the canonical approval view, `AllocationProposalApprovalForm` and its original signed snapshot. The drawer and full page display the same snapshot mapping and POST to the same URL. Stale approvals return to the full page with a reload action. The service still compares the snapshot and saved proposal under lock, then checks availability. Existing rejection, cancellation, withdrawal, refresh, revision and legacy routes retain their existing service behavior.

## Changed files and shared components

- Backend and coverage in `apps/assignments/forms.py`, `apps/assignments/tests.py`, `apps/assignments/views/allocation_choices.py` and `apps/assignments/views/allocation_views.py`.
- Workspace templates in `templates/assignments/allocation_workspace.html`, `allocation_students.html`, `allocation_schedule_summary.html`, `allocation_review.html` and `allocation_manual_workspace.html`.
- Request and approval templates in `templates/assignments/allocation_request_list.html`, `allocation_request_detail.html`, `allocation_action.html`, `allocation_approval_drawer.html` and `allocation_proposed_beds.html`.
- Styling and progressive enhancement in `static/css/components.css`, `static/js/allocation-workspace.js` and `static/js/record-drawer.js`.
- This acceptance report.

The workspace reuses the shared progress and form components, CampusDorm tokens, D3 inventory queries and bed state tiles, Bootstrap controls and icons, status pills and the D2 record drawer. Candidate display stays bounded at 50 rows and inventory display at eight rooms. Roster eligibility is scoped in SQL. Selected-room bed options are read once for rendering and shared across native mapping fields. Full per-choice validation and transactional rechecks still apply when reviewing or submitting.

## Verification

Verification used disposable loopback PostgreSQL and fictional data. The configured application database was outside the verification run. The test password hasher was changed only in the test process. Five regression cases cover cross-page and cross-search roster state, context changes and the cap, exact review and duplicate beds, signed drawer approval and the three strategies under each authorized role.

- The focused PostgreSQL suite passed all 157 tests in 75.209 seconds. The full suite passed all 1,454 tests in 284.200 seconds, including migration and rollback coverage, using two isolated worker databases. Django system checks, migration drift, JavaScript syntax checks and Git whitespace checks passed.
- Chrome captured 40 baseline and 55 updated screenshots across 1440, 1024, 768, 390 and 320 CSS pixels. Coverage includes single and multiple student selections, methods, Automatic review, Recommended alternatives and exact review, Manual mapping and review, request details, full-page proposal review and the drawer. The harness served the project's pinned Bootstrap assets from verified copies because the CDN was unavailable in the sandbox. Every updated screen stayed within one CSS pixel of the viewport. The baseline Manual mapping view overflowed at 1024, 768, 390 and 320 pixels.
- The captures are in the task visualization directory under `uat-d5/screenshots/before` and `uat-d5/screenshots/after`. The same fictional building and roster were used for the baseline and updated application.
- Chrome verified keyboard checkbox selection, selection retention across search and multiple candidate pages, all three method screens, duplicate-bed prevention in the enhanced manual workspace, the native manual form with application JavaScript blocked, and Escape with focus return in the proposal drawer. Chrome's accessibility tree exposed the expected named checkbox and search field. Screen-reader testing and a full automated accessibility audit remain pending.
- After browser approval from the drawer, PostgreSQL contained one completed proposal and one reservation for its exact reviewed bed. The preview interactions produced no other allocation requests or assignments.
- No schema, migration, dependency or production setting changes.

## Checkpoint

This report travels with the dedicated local UAT-D5 commit. Run `git log -1 --format=%H -- docs/UAT_D5_ALLOCATION_EXPERIENCE_ACCEPTANCE.md` for its SHA. Working-tree entries outside the checkpoint are the existing modification to `templates/landing_page.html` and the seven existing untracked owner files, `docs/CAMPUSDORM_DESIGN_SPEC.md`, `docs/CODEX_IMPLEMENTATION_A2_Exact_Bed_Booking.md`, `docs/CODEX_IMPLEMENTATION_A3_Administrative_Allocation.md`, `docs/CODEX_IMPLEMENTATION_A4_Housing_Lifecycle.md`, `docs/CODEX_UAT_S1_ACCOUNT_ACTIVATION.md`, `docs/PRODUCT_UI_UX_STANDARD.md` and `profile_test_results.txt`. The historical account activation incident remains open.
