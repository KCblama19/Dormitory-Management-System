# UAT-D6 booking experience acceptance

Implementation commit `a2f45f2cb545ab14f5370d22ce3c0dccce586a81` on `feature/production-readiness`, based on `979af628cd51b687a1a5a5d1485fd657a334707d`. The acceptance report is recorded in a separate local commit so it can cite the implementation SHA.

## Student booking

The student workflow uses Find accommodation, Choose beds and Review booking. The existing authorized discovery queries still determine the campus, buildings and rooms. A room search can go straight to eligible rooms, while building browsing remains available. Existing profile and dashboard links continue to open booking discovery.

List and schematic Map selection use the exact beds accepted by the native form. The map also identifies held, reserved, occupied and unavailable positions without showing occupant information. The group picker maps one bed to each member of the saved roommate group, disables duplicate choices in the browser and enforces distinct beds on the server. Editing the review preserves valid choices. Changing search context explains that bed selection must be made again.

The server signs the reviewed actor, room, period, planned arrival, group where applicable, and exact mapping. A preview creates no request, hold or reservation. Solo submission can create a temporary hold while staff review the request. Group submission sends invitations and acquires no beds. Final unanimous acceptance revalidates the entire mapping and acquires all holds atomically. Changed rosters or reviewed selections require fresh review.

The invitation page shows the organizer, group, room and requested bed, deadline and current consent. The student can accept directly or confirm a decline that closes the application. Both actions use CSRF-protected POST. Expired or resolved invitations have no active response action. The student ticket distinguishes a hold, legacy approval and a confirmed reservation and keeps consent details specific to group bookings.

## Staff booking

The queue keeps pending review, awaiting roommates, history and legacy reconciliation. All requests, Individual and Group preserve compatible search, period and section filters and start on the first page when switched. Counts are annotated in the queue query. A scalar subquery reads the solo applicant's requested bed position without running a participant query for each row. Ticket participants and holds are loaded in bulk.

Authorized reviewers can enter the check-in deadline, expected checkout, grace days and decision notes in the drawer and submit Approve and reserve. The existing approval endpoint checks the signed reviewer, booking and mapping against the active holds in the service transaction. The reservation uses exactly the approved beds and physical check-in remains a separate operation. Rejection uses the existing optional reason and releases holds through the existing service. Inline forms show validation errors, protect against duplicate browser submissions and provide a full-page recovery path. The canonical detail, approval and rejection routes support native navigation and forms.

The decision response returns to the scoped building queue with its original filters and page. The queue clamps a page that no longer exists. Chrome confirmed removal of decided rows from pending review, preservation of filters, Escape and focus return. The browser restores queue scroll when session storage is available. Legacy reconciliation continues through its dedicated actions.

Booking periods retain required academic classification for new periods and existing unclassified records. The editor prefills the active current year when available and displays the campus timezone and offset. Upcoming, Open and Closed follow the authoritative timestamps. The existing services and campus-local datetime validation handle saves.

## Shared components

Shared workflow progress, D3 bed inventory queries and status tiles, D5 selection presentation, D2 URL filters and clickable records, the native record drawer, Bootstrap form controls, pagination, status pills and workspace feedback. No schema changes or new dependencies.

## Verification

- Focused PostgreSQL booking tests passed all 39 cases. Four additional tests cover exact solo review and editing, stale drawer approval and filter continuity, rejection and return URL scope, and expiry of the invitation response action. Existing end-to-end housing and import tests now complete the signed review before booking submission, retaining their original housing assertions.
- The complete PostgreSQL regression passed all 1,458 tests in 268.908 seconds, including migration and rollback coverage. It used two isolated worker databases and a process-local MD5 password hasher. Django system checks, migration drift checks against the migrated disposable database, JavaScript syntax checks and Git whitespace checks passed.
- Chrome captured 70 baseline and 100 updated screenshots at 1440, 1024, 768, 390 and 320 CSS pixels. Screens include eligible discovery results, individual and group selection, exact review, invitation response, student details, individual and group queues, the detail drawer, inline decisions and validation, and booking period list and forms. All updated captures stayed within one CSS pixel of the viewport.
- Browser checks exercised keyboard Space on a bed tile, Escape and opener focus restoration in the drawer, the accessible name of Approve and reserve, duplicate group mapping prevention, inline required schedule validation, successful approval and rejection, invitation acceptance, booking period creation and editing, and native booking selection with its enhancement script blocked. The Django tests cover native decision posts. Screen-reader testing and a comprehensive automated accessibility audit were outside this run.
- Disposable PostgreSQL confirmed the approved request reserved its exact reviewed bed in RESERVED status, the rejection released its hold, and the final invitation acceptance held both mapped beds. The previews created no extra bookings or holds. A browser-created period survived editing with the expected UTC equivalents of its Shanghai-local opening and closing times and retained its academic year. No original, rehearsal or owner UAT database was used.
- Screenshots and viewport measurements are in `C:/Users/abrah/.codex/visualizations/2026/12/14/01a273c3-789f-70f0-be53-1b440396992c/screenshots` and the adjacent `browser-results.json`. Chrome used verified local copies of the project's pinned Bootstrap assets for the capture.

## Changed files

- `apps/assignments/tests.py`
- `apps/bookings/forms.py`
- `apps/bookings/services/booking_service.py`
- `apps/bookings/tests.py`
- `apps/bookings/views.py`
- `apps/profiles/tests/test_profile_import_workflow.py`
- `static/css/components.css`
- `static/js/booking-summary.js`
- `static/js/record-drawer.js`
- `templates/bookings/includes/booking_summary.html`
- `templates/bookings/includes/detail.html`
- `templates/bookings/includes/exact_bed_picker.html`
- `templates/bookings/includes/inline_decision.html`
- `templates/bookings/includes/inline_decision_result.html`
- `templates/bookings/includes/operation_form.html`
- `templates/bookings/includes/staff_ticket_record.html`
- `templates/bookings/includes/ticket_body.html`
- `templates/bookings/includes/ticket_fragment.html`
- `templates/bookings/staff/booking_decision.html`
- `templates/bookings/staff/booking_period_form.html`
- `templates/bookings/staff/booking_period_list.html`
- `templates/bookings/staff/booking_queue.html`
- `templates/bookings/student/booking_form.html`
- `templates/bookings/student/booking_invitation.html`
- `templates/bookings/student/booking_list.html`
- `templates/bookings/student/discovery.html`
- `docs/UAT_D6_BOOKING_EXPERIENCE_ACCEPTANCE.md`

## Working tree and release status

The remaining working-tree entries are the pre-existing edit to `templates/landing_page.html` and untracked `docs/CAMPUSDORM_DESIGN_SPEC.md`, `docs/CODEX_IMPLEMENTATION_A2_Exact_Bed_Booking.md`, `docs/CODEX_IMPLEMENTATION_A3_Administrative_Allocation.md`, `docs/CODEX_IMPLEMENTATION_A4_Housing_Lifecycle.md`, `docs/CODEX_UAT_S1_ACCOUNT_ACTIVATION.md`, `docs/PRODUCT_UI_UX_STANDARD.md`, and `profile_test_results.txt`.

The [UAT-S1 disposition](UAT_S1_ACCOUNT_ACTIVATION_ACCEPTANCE.md) records the later owner update and conditions for reopening the historical report.
