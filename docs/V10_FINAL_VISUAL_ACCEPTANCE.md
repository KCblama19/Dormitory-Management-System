# V10 final visual acceptance

V10 started on `feature/frontend-rebuild` at `e00bcf4bb5152aedbfa6741c163ddc90e5c84023` with a clean tree. The ending checkpoint is the local commit containing this report. Run `git log -1 --format=%H -- docs/V10_FINAL_VISUAL_ACCEPTANCE.md` for its full SHA. The session report records that SHA and the post-commit tree check. Owner acceptance is pending.

The workspace specification in this checkout is [FRONTEND_DESIGN.md](FRONTEND_DESIGN.md). The V10 package supplied 46 original screenshots, their historical index, the implementation specification and the carry-forward registers. Historic Django screenshots showing filter defects are comparison baselines. V4-09 is a preservation target. Both record drawers use the right edge, and operation feedback uses the bottom-right safe area.

## Implemented correction

The open select reference V1-06 has a white menu, navy labels and a pale slate option highlight sampled at `#eef2f6`. The rendered V9 selection used green. V10 applies the sampled highlight to selected, hovered and keyboard-active options in the shared combobox and timezone picker. The combobox keeps its checkmark and the active option retains an outline. This is a stylesheet change. Django fields, form values, role scope and application workflows continue through the same code paths.

## Browser evidence

Capture paths below are relative to the local V10 visualization directory for chat `01a268bd-7ef3-7961-b969-378a02af9a7b`. References, browser scripts and screenshots are private and external to Git. Playwright used a dedicated loopback PostgreSQL preview database with fictional records and the existing pinned Bootstrap and Icons mirror. Chromium 159.0.8154.6 covered the main audit. Edge 158.0.4370.61 replayed the neutral open filter, Escape and right bed drawer. The initial broad checkpoint capture had a test-harness stylesheet response error. The repeated baseline served the checkpoint CSS through the browser harness. The main baseline ran the V9 checkout before the stylesheet change.

Broad desktop captures are 1280 × 900. The selected component replays use 1440 × 900, 1280 × 900, 390 × 844 or 320 × 844 as shown by filenames. Browser replays asserted page-level horizontal fit where recorded. Some snapshots use a representative state, as specified below. Capture-only entries establish the rendered state. They do not establish that every operation from the page was executed.

## Reference comparison and historical aliases

A short alias such as V3 means the V3 package reused the exact filename shown in the first column. A full alias records a different filename in that package. Adapted rows document the supported composition and the relevant difference from the prototype. A 1280 px or 1440 px capture represents desktop unless the row or filename indicates mobile.

| Unique reference | Historical packages and aliases | Actual surface and role | Baseline / final PNG | Verdict and comparison |
| --- | --- | --- | --- | --- |
| V1-01-dashboard-collapsed.png | V1, V3 | Dashboard, administrator, collapsed navigation | `baseline-routes/admin-collapsed.png` / `final-routes/admin-collapsed.png` | Adapted. Icon rail and operations grid. Current workload and inventory use scoped Django counts instead of the prototype desk schedule and activity feed. |
| V1-02-dashboard-expanded.webp | V1, V3 | Dashboard, administrator, expanded navigation | `baseline-routes/admin-expanded.png` / `final-routes/admin-expanded.png` | Adapted. Expanded rail and operational dashboard hierarchy. Dedicated floor detail holds the interactive inventory. |
| V1-03-account-menu.webp | V1 | Account menu, administrator | `baseline-routes/admin-account-menu.png` / `final-routes/admin-account-menu.png` | Adapted. Anchored menu and sign-out. Persistent notifications remain expressly unavailable. |
| V1-04-student-directory-filter.webp | V1 | Students, administrator, open directory filter | `baseline-extra/student-directory-picker.png` / `final-extra/student-directory-picker.png` | Corrected. White popup and neutral option highlight. The directory uses actual admission, eligibility and account filters. |
| V1-05-create-student-modal.webp | V1 | Students, administrator, create | `baseline-routes/student-create-modal.png` / `final-routes/student-create-modal.png` | Adapted. Three-column modal and footer. Provisioning captures identity and routes to protected delivery. Academic placement remains a separate record. |
| V1-06-form-select-open.png | V1 | Students, administrator, open provisioning selector | `baseline-routes/student-modal-picker.png` / `final-routes/student-modal-picker.png` | Corrected. Open option surface matches the pale slate sample, with a keyboard outline and submission through the native field. Gender is the analogous provisioning selector. |
| V1-07-edit-student-modal.webp | V1 | Students, administrator, edit | `baseline-routes/student-edit-modal.png` / `final-routes/student-edit-modal.png` | Adapted. Wide form, dark backdrop and persistent footer. Editable fields follow profile permissions. |
| V1-08-delete-confirmation.webp | V1, V5 | Universities, administrator, deletion confirmation | `baseline-extra/university-delete-modal.png` / `final-extra/university-delete-modal.png` | Adapted. Dedicated consequential confirmation and explicit Delete. Django retains its own deletion guard. |
| V1-09-directory-error-toast.webp | V1, V5 | Universities, administrator, operation alert | `baseline/1440-alert-right.png` / `final/1440-alert-right.png` | Adapted. Bottom-right placement, compact icon and dismiss control. Capture uses a successful save; the blocked-deletion severity replay remains open. |
| V1-10-mobile-dashboard.webp | V1, V3 | Dashboard, administrator, mobile | `baseline/390-admin-dashboard.png` / `final/390-admin-dashboard.png` | Adapted. Mobile heading, tiles and stacked data panels. Data and unsupported prototype widgets follow administrator scope. |
| V1-11-mobile-drawer.webp | V1 | Dashboard, administrator, mobile navigation | `baseline-routes/mobile-navigation.png` / `final-routes/mobile-navigation.png` | Adapted. Left offcanvas with a close action and scoped nav. |
| V1-12-navigation-lower-groups.webp | V1 | Dashboard, administrator, lower mobile navigation groups | `baseline-routes/mobile-navigation-lower.png` / `final-routes/mobile-navigation-lower.png` | Adapted. Scroll stays in the navigation pane. Actual academic and housing links replace prototype monitoring tools. |
| V2-01-current-django-filter-bar.webp | V2 | Students, administrator, toolbar | `baseline-routes/student-list.png` / `final-routes/student-list.png` | Adapted. Historical Django defect evidence. Search and actual filters share one toolbar with named controls. |
| V2-02-base44-filter-bar.webp | V2 | Students, administrator, toolbar | `baseline-routes/student-list.png` / `final-routes/student-list.png` | Adapted. Joined search and pickers above the table. Apply preserves explicit GET submission. |
| V3-01-student-expanded.webp | V3, V8 V8-03-inherited-student-desktop.webp | Dashboard, student, expanded navigation | `baseline-routes/student-dashboard.png` / `final-routes/student-dashboard.png` | Adapted. Current accommodation and student tasks take priority. No persistent notification panel. |
| V3-02-student-collapsed.webp | V3 | Dashboard, student, collapsed navigation | `baseline-routes/student-dashboard-collapsed.png` / `final-routes/student-dashboard-collapsed.png` | Adapted. Same portal content and role navigation in the icon rail. |
| V3-03-student-mobile.webp | V3, V8 V8-04-inherited-student-mobile.webp | Dashboard, student, mobile | `baseline/390-student-dashboard.png` / `final/390-student-dashboard.png` | Adapted. Residence/booking priority and stacked learner actions. The fixture has an active booking. |
| V3-04-discovery-future-V7.webp | V3 | Dated discovery, student | `baseline-extra/discovery-buildings.png` / `final-extra/discovery-buildings.png` | Adapted. Building cards carry dated compatible capacity. Campus is scoped by eligibility and unsupported amenities are omitted. |
| V4-01-accounts-directory.webp | V4 | Standalone Accounts directory | — / — | Non-applicable. Account controls live on authorized Student and Staff profiles. D35 retains the standalone scope decision. |
| V4-02-account-modal.webp | V4 | Invite account modal | — / — | Non-applicable. No account invitation workflow. Existing provisioning and claim are the supported path. |
| V4-03-staff-directory.webp | V4 | Staff directory, administrator | `baseline-routes/staff-list.png` / `final-routes/staff-list.png` | Adapted. Metrics, contextual building and role cells, filter toolbar and named row actions. Claimed state is independent from staff status. |
| V4-04-staff-edit-dialog.webp | V4 | Staff directory, administrator, edit | `baseline-routes/staff-edit-modal.png` / `final-routes/staff-edit-modal.png` | Adapted. Two-column modal. Existing authorization separates identity edits, roles and building responsibilities. |
| V4-05-student-directory-full.webp | V4 | Student directory, administrator | `baseline-routes/student-list.png` / `final-routes/student-list.png` | Adapted. Metrics and readable rows. Actual account, admission and eligibility statuses and pagination replace prototype-only columns. |
| V4-06-student-edit-dialog.webp | V4 | Student directory, administrator, edit | `baseline-routes/student-edit-modal.png` / `final-routes/student-edit-modal.png` | Adapted. Same editable form as V1-07. Academic/campus lifecycle actions remain separate. |
| V4-07-student-filtered-empty.webp | V4 | Student directory, administrator, filtered empty | `baseline-routes/student-empty.png` / `final-routes/student-empty.png` | Adapted. Empty results stay inside the table with filter controls and reset. Fixture uses a name search. |
| V4-08-booking-future-V7.webp | V4 | Individual booking, student | `baseline-routes/solo-booking.png` / `final-routes/solo-booking.png` | Adapted. Numbered selection and right summary. Student chooses a room and the service chooses beds. |
| V4-09-current-django-bulk-import-upload.webp | V4 | Bulk import upload, administrator | `baseline-routes/import-upload.png` / `final-routes/import-upload.png` | Adapted. Preservation reference. Six-stage vertical rail, template downloads and upload panel retain the published hierarchy. |
| V5-01-campus-directory.webp | V5 | Campus directory, administrator | `baseline-routes/campus-list.png` / `final-routes/campus-list.png` | Adapted. Search and a concise campus identity with policy-backed status and related links. |
| V5-02-campus-edit.png | V5 | Campus directory, administrator, edit | `baseline-routes/campus-edit-modal.png` / `final-routes/campus-edit-modal.png` | Adapted. Centered two-column edit dialog with actual geography and IANA timezone controls. |
| V5-03-floor-directory.webp | V5 | Floor directory, administrator | `baseline-routes/floor-list.png` / `final-routes/floor-list.png` | Adapted. Joined table with scoped building filter and explicit status. Building name has campus context. |
| V5-04-bed-edit-and-directory.webp | V5 | Bed directory, administrator, edit position | `baseline-routes/bed-edit-modal.png` / `final-routes/bed-edit-modal.png` | Adapted. Position edit is distinct from operational actions and assignment state. |
| V5-05-floor-directory-variant.png | V5 | Floor directory variant, administrator | `baseline-routes/floor-list.png` / `final-routes/floor-list.png` | Adapted. Retains the same floor directory and canonical parent links. |
| V5-06-floor-map-bed-inspector.webp | V5 | Floor inventory, administrator, bed overlay | `baseline/1440-bed-open.png` / `final/1440-bed-open.png` | Adapted. Compact room tiles and legend use real inventory. The right drawer supersedes this older modal; direct assignment stays in allocation. |
| V5-07-campus-directory-variant.png | V5 | Campus directory variant, administrator | `baseline-routes/campus-list.png` / `final-routes/campus-list.png` | Adapted. Same campus directory and status labeling as V5-01. |
| V5-08-campus-edit-variant.webp | V5 | Campus edit variant, administrator | `baseline-routes/campus-edit-modal.png` / `final-routes/campus-edit-modal.png` | Adapted. Same campus edit dialog as V5-02 with server-owned geography and timezone. |
| V5-09-building-directory.webp | V5 | Building directory, administrator | `baseline-routes/building-list.png` / `final-routes/building-list.png` | Adapted. Contextual campus, policy and physical bed count preserve directory purpose. |
| V6-01-current-building-filter-open.webp | V6 | Building directory, administrator, open campus filter | `baseline/1440-building-filter.png` / `final/1440-building-filter.png` | Corrected. Historical defect evidence. Short labels, a named all-campus choice and contained neutral popup replace the blue native list in enhanced mode. |
| V6-02-current-building-directory.webp | V6 | Building directory, administrator, closed filter | `baseline-routes/building-list.png` / `final-routes/building-list.png` | Adapted. Historical defect evidence. Entity-specific headers and campus links distinguish duplicate names. |
| V6-03-current-floor-filter-open.webp | V6 | Floor directory, administrator, open building filter | `baseline/1440-floor-filter.png` / `final/1440-floor-filter.png` | Corrected. Historical defect evidence. Duplicate building options expose campus/code, with neutral active and selected colors. |
| V6-04-base44-bed-inspection-drawer.webp | V6, V8 V8-02-inherited-bed-inspection.webp | Floor inventory, administrator, right bed drawer | `baseline/1440-bed-open.png` / `final/1440-bed-open.png` | Adapted. Right-side facts and full-width canonical manage action. Maintenance is unavailable with no reservation, occupancy or hold shown for that bed. |
| V6-05-base44-booking-groups.webp | V6, V7 V7-04-admin-group-table.webp | Booking queue, administrator | `baseline-routes/booking-queue.png` / `final-routes/booking-queue.png` | Adapted. Group records belong to the scoped building queue and participant roster. The prototype standalone group index has no route. |
| V6-06-base44-holds.png | V6, V7 V7-05-holds-table.png | Booking details and holds, manager | `baseline-routes/manager-ticket-holds.png` / `final-routes/manager-ticket-holds.png` | Adapted. Holds live on authorized booking details with contextual bed labels and lifecycle facts. The standalone prototype holds table has no route. |
| V6-07-base44-transfers.webp | V6, V8 V8-01-base44-transfers.webp | Assignment transfers, administrator | `baseline-routes/transfers.png` / `final-extra/transfer-queue-populated.png` | Adapted. Transfers are a work view under Assignments. The final replay populated a pending transfer and opened the manager's source/destination comparison. |
| V7-01-discovery.webp | V7 | Dated discovery, student | `baseline-extra/discovery-buildings.png` / `final-extra/discovery-buildings.png` | Adapted. Dated eligible building cards with direct room selection. Counts use compatible room capacity and the planned check-in date. |
| V7-02-individual-booking.webp | V7 | Individual booking, student, selection and summary | `baseline-routes/solo-booking.png` / `final-routes/solo-booking.png` | Adapted. Selection-and-summary layout uses room-level choice and real planned check-in and period. |
| V7-03-group-booking.webp | V7 | Group booking, student, selection and summary | `baseline-routes/group-booking.png` / `final-routes/group-booking.png` | Adapted. Room choice, roster and summary follow eligible capacity. Holds remain contingent on consent. |

## Route and role coverage

These are observed canonical route examples from the synthetic dataset. Dynamic IDs and dates are fixture-specific.

| Canonical URL | Role | CSS width | Capture | Result |
| --- | --- | ---: | --- | --- |
| `/accounts/dashboard/` | administrator | 1280 | `final-routes/admin-expanded.png` | Rendered |
| `/profiles/` | administrator | 1280 | `final-routes/student-list.png` | Rendered |
| `/profiles/staff/` | administrator | 1280 | `final-routes/staff-list.png` | Rendered |
| `/profiles/degrees/` | administrator | 1280 | `final-routes/degree-list.png` | Rendered |
| `/profiles/departments/` | administrator | 1280 | `final-routes/department-list.png` | Rendered |
| `/profiles/majors/` | administrator | 1280 | `final-routes/major-list.png` | Rendered |
| `/profiles/programs/` | administrator | 1280 | `final-routes/program-list.png` | Rendered |
| `/profiles/academic-years/` | administrator | 1280 | `final-routes/academic-year-list.png` | Rendered |
| `/profiles/enrollments/` | administrator | 1280 | `final-routes/enrollment-list.png` | Rendered |
| `/profiles/campus-assignments/` | administrator | 1280 | `final-routes/campus-assignment-list.png` | Rendered |
| `/profiles/imports/` | administrator | 1280 | `final-routes/import-history.png` | Rendered |
| `/accommodation/campuses/` | administrator | 1280 | `final-routes/campus-list.png` | Rendered |
| `/accommodation/buildings/` | administrator | 1280 | `final-routes/building-list.png` | Rendered |
| `/accommodation/floors/` | administrator | 1280 | `final-routes/floor-list.png` | Rendered |
| `/accommodation/rooms/` | administrator | 1280 | `final-routes/room-list.png` | Rendered |
| `/accommodation/beds/` | administrator | 1280 | `final-routes/bed-list.png` | Rendered |
| `/accommodation/bed-configurations/` | administrator | 1280 | `final-routes/bed-configuration-list.png` | Rendered |
| `/university/` | administrator | 1280 | `final-routes/university-list.png` | Rendered |
| `/assignments/` | administrator | 1280 | `final-routes/assignment-list.png` | Rendered |
| `/assignments/allocations/` | administrator | 1280 | `final-routes/allocation-request-list.png` | Rendered |
| `/assignments/allocations/automatic/` | administrator | 1280 | `final-routes/automatic-allocation.png` | Rendered |
| `/assignments/allocations/automatic/group/` | administrator | 1280 | `final-routes/automatic-group-allocation.png` | Rendered |
| `/assignments/allocations/recommended/prepare/` | administrator | 1280 | `final-routes/recommended-allocation-prepare.png` | Rendered |
| `/assignments/allocations/manual/prepare/` | administrator | 1280 | `final-routes/manual-allocation-prepare.png` | Rendered |
| `/bookings/staff/` | administrator | 1280 | `final-routes/staff_booking_entry.png` | Rendered |
| `/accommodation/campuses/1/` | administrator | 1280 | `final-routes/campus-detail.png` | Rendered |
| `/accommodation/buildings/1/` | administrator | 1280 | `final-routes/building-detail.png` | Rendered |
| `/accommodation/floors/1/` | administrator | 1280 | `final-routes/floor-detail.png` | Rendered |
| `/accommodation/rooms/3/` | administrator | 1280 | `final-routes/room-detail.png` | Rendered |
| `/accommodation/beds/1/` | administrator | 1280 | `final-routes/bed-detail.png` | Rendered |
| `/accommodation/bed-configurations/1/` | administrator | 1280 | `final-routes/bed-configuration-detail.png` | Rendered |
| `/profiles/6/` | administrator | 1280 | `final-routes/student-detail.png` | Rendered |
| `/profiles/staff/1/` | administrator | 1280 | `final-routes/staff-detail.png` | Rendered |
| `/profiles/campus-assignments/1/` | administrator | 1280 | `final-routes/campus-relationship.png` | Rendered |
| `/accommodation/buildings/1/setup/` | administrator | 1280 | `final-routes/building-setup.png` | Rendered |
| `/accommodation/rooms/3/update/` | administrator | 1280 | `final-routes/room-update.png` | Rendered |
| `/bookings/staff/buildings/1/` | administrator | 1280 | `final-routes/booking-queue.png` | Rendered |
| `/accommodation/floors/1/?view=table` | administrator | 1280 | `final-routes/floor-room-table.png` | Rendered |
| `/assignments/?work=transfers` | administrator | 1280 | `final-routes/transfers.png` | Rendered |
| `/profiles/?q=never-present-v10` | administrator | 1280 | `final-routes/student-empty.png` | Rendered |
| `/accounts/dashboard/` | manager | 1280 | `final-routes/manager-dashboard.png` | Rendered |
| `/profiles/staff/me/` | manager | 1280 | `final-routes/manager-self.png` | Rendered |
| `/bookings/staff/buildings/1/` | manager | 1280 | `final-routes/manager-booking-queue.png` | Rendered |
| `/bookings/staff/buildings/1/periods/` | manager | 1280 | `final-routes/manager-booking-periods.png` | Rendered |
| `/accounts/dashboard/` | staff | 1280 | `final-routes/staff-dashboard.png` | Rendered |
| `/profiles/staff/me/` | staff | 1280 | `final-routes/staff-self.png` | Rendered |
| `/bookings/staff/buildings/1/` | staff | 1280 | `final-routes/staff-booking-queue.png` | Rendered |
| `/accounts/dashboard/` | student | 1280 | `final-routes/student-dashboard.png` | Rendered |
| `/bookings/new/?planned_check_in=2026-12-13` | student | 1280 | `final-routes/discovery.png` | Rendered |
| `/bookings/new/?planned_check_in=2026-12-13&stage=select&building_id=1&room_id=3` | student | 1280 | `final-routes/solo-booking.png` | Rendered |
| `/bookings/group/new/?planned_check_in=2026-12-13&stage=select&building_id=1&room_id=3&group_id=1` | student | 1280 | `final-routes/group-booking.png` | Rendered |
| `/bookings/roommate-groups/?` | student | 1280 | `final-routes/roommate-groups.png` | Rendered |
| `/profiles/me/?` | student | 1280 | `final-routes/student-profile.png` | Rendered |
| `/assignments/?` | student | 1280 | `final-routes/student-residence.png` | Rendered |
| `/assignments/?scope=all` | student | 1280 | `final-routes/student-history.png` | Rendered |
| `/` | public | 390 | `final-routes/landing.png` | Rendered |
| `/accounts/login/` | public | 390 | `final-routes/login.png` | Rendered |
| `/accounts/claim/` | public | 390 | `final-routes/claim-first.png` | Rendered |

| Additional route or state family | Replay and remaining scope |
| --- | --- |
| Accounts and workspace | Administrator page jump by keyboard and mobile navigation open/scroll/Escape were exercised. See `final-routes/admin-account-menu.png`, `mobile-navigation.png` and `mobile-navigation-lower.png`. Public login and initial claim render are in the route table. At 390 px, the synthetic claim replay verified credentials, failed and corrected date of birth, set a password and reached the sign-in confirmation. See `final-extra/claim-identity.png`, `claim-invalid-identity.png`, `claim-password.png` and `claim-complete.png`. Role dashboards also have 390 px captures under `final/`. |
| Student and Staff operations | Administrator create/edit dialogs and profile detail, plus staff and manager self profiles, were captured. Protected student receipt replay tested masking and Show/Hide. Remaining action confirmations, staff credential delivery and bound invalid People forms need representative browser replay. |
| Academic workflows | The degree, department, major, program, year, enrollment and campus placement directories and a campus record render are recorded above. Enrollment lifecycle, catalog dialogs and campus-placement transitions were not replayed individually in the browser. |
| Imports | `final-routes/import-upload.png` and `import-mapping-open.png` show progress, a fictional CSV and the inserted mapping picker. Steps 4–6, XLSX, full run and protected bulk credential delivery need the separate manual walkthrough. |
| Accommodation | University through bed configuration, inventory/table, parent links, setup and room reconfiguration form rendered. The campus dialog received its region options dynamically and opened the timezone picker, then retained invalid fields. Building dual submit, room generation confirmation and the committed-room impact preview need manual replay. |
| Allocation | Strategy route entry screens and request directory rendered. Manual allocation inserted a row, restored focus to the new student control, retained unique select IDs and opened the bed picker in `final-extra/manual-allocation-inserted-picker.png`. Confirmations, stale states, strategy outcomes and role denials remain open in the browser. |
| Booking | Dated discovery and selected solo/group summaries captured. Staff and manager each opened the scoped queue and canonical ticket, and the manager periods route rendered. Student drawer showed its authorized withdrawal and full-details links. Consent, period editing, staff review mutations and group queue progression require browser replay. |
| Housing lifecycle | Administrator current and transfer work views and student residence/history rendered. A synthetic checked-in assignment produced a real pending transfer. The manager decision and student residence appear in `final-extra/manager-transfer-comparison.png` and `student-residence-populated.png`. Arrival, extension, checkout, eligibility, termination and physical confirmations need individual browser replay. |
| Django admin and auxiliary routes | Django admin has its own framework UI. Claim exits, logout, import report/credential downloads and location/fragment responses are functional routes with no separate CampusDorm composition. The location and drawer requests were exercised from their consumers. |

## VIS-01–08

| ID | Implementation | V10 verification | Owner |
| --- | --- | --- | --- |
| VIS-01 | Right bed drawer and canonical manage link | Chromium Enter, Shift+Tab/Tab wrap, Escape and focus return at desktop/mobile/narrow widths, Edge open, native link and automated scope checks. | Pending |
| VIS-02 | Compact floor inventory, textual state legend and room table | Chromium captured a populated six-room inventory, switched to the table through its canonical query and inspected Maintenance and Held beds. Other visual state combinations still require a populated replay. | Pending |
| VIS-03 | Right booking drawer and standalone protected receipt | Chromium verified student drawer position and full-details link at 1440, 390 and 320 px, including keyboard open and focus return on narrow widths. A synthetic student issuance showed the masked receipt at desktop and mobile and tested Show/Hide without capturing a revealed secret. Bulk re-authentication browser replay remains open. | Pending |
| VIS-04 | Contextual duplicate building choices | Chromium filtered identical names by Harbor campus, selected by keyboard and submitted the exact building ID. Native fallback submitted the same ID. | Pending |
| VIS-05 | Parent labels and canonical links in floors, rooms and beds | Populated captures show the parent routes and distinguishing campus/building context. Direct bed fallback and floor inventory links exercised. A full click-through of every direction remains open. | Pending |
| VIS-06 | Short campus labels and named blanks | Chromium captured the short campus list. Academic placement retains date-sensitive university/timezone context by design. Same-name university disambiguation was not separately captured. | Pending |
| VIS-07 | Neutral enhanced dropdown and timezone highlights | Chromium at desktop/mobile/narrow widths and actual 200% for the building filter. Also recorded campus/region/modal, provisioning and import mapping options. Edge asserted the exact computed color and keyboard Escape. Native building fallback worked with scripts disabled. | Pending |
| VIS-08 | Targeted shared styling and fidelity review | All 46 originals and aliases are mapped. The matrix flags partial states and the manual replay covers unavailable verification. | Pending |

## Accessibility and remaining verification

- Actual Chromium tab zoom used the browser's tab API at 200%, yielding 720 effective CSS pixels from a 1440 px viewport. The filter and bed inspector remained usable and the drawer returned focus. Under `zoom-200/` the public sign-in/claim, staff dashboard, manager booking queue, student residence, administrator People directory and Add student dialog with open picker reflowed without page-level overflow on navigation. The dialog Save action remained reachable. Repeat on the receipt, import and both booking modes. Scroll wide tables inside their own region and confirm actions stay reachable.
- Chromium exercised Arrow Down, typed filtering, Enter, Escape, drawer Tab wrap and mobile navigation focus return. The native floor select and bed detail link worked with scripting disabled. Repeat native People CRUD and errors, booking withdrawal, lifecycle forms and campus location fallback. On Assignments at 1280 px the closed campus and lifecycle selections can truncate. The opened list exposes the full text. Review toolbar reflow before closing D01.
- The popup navy text against the sampled slate highlight is approximately 15.9:1. The keyboard outline remains separate from selection. Verify remaining color pairs, field errors, table focus, status/indicator contrast and touch targets across the full route set. Reduced-motion preference was emulated for the mobile workspace navigation, which opened and closed by keyboard. Drawer, modal and scrolling motion still need broader replay.
- Firefox and WebKit were unavailable in the installed Playwright browser inventory. Open the same 1280 px Floors route in Firefox and Safari/WebKit, apply the duplicate-name filter, open and Escape-close a bed drawer and a campus dialog, then repeat at 390 px. Confirm native select fallback in browsers without the enhanced popup API.
- Dedicated spoken output was unavailable. On Windows, start Narrator with **Win+Ctrl+Enter** or start NVDA. In Chromium, navigate by Tab to the duplicate-name Building combobox, open it, filter and select with arrows and Enter. Listen for label, expanded state, option context and selection. Open both drawers and an invalid modal, then check titles, focus containment/return, field errors and announcements. Walk the import steps to hear the current stage. Verify that a bottom-right notice is announced once and that dismissal returns focus to a usable point.
- For the owner replay, start with `baseline/1440-floor-filter.png` and `final/1440-floor-filter.png`. Then open `final/320-bed-open.png`, `final/1440-booking-right.png`, `final/390-alert-right.png`, `final/1440-receipt-masked.png` and `final-routes/solo-booking.png`. Follow the floor-to-room-to-bed links, compare the upload rail and student residence, and repeat the notification with a blocked operation. Dismiss it and confirm the underlying workspace remains clickable. Keep synthetic passwords out of evidence.

## D01–D48 dispositions

Original obligations remain in the private master register. These rows apply the V10 observations to the individual V9 dispositions.

| ID | Disposition and next checkpoint |
| --- | --- |
| D01 | Corrected the enhanced dropdown palette with before/after evidence. Some closed lifecycle filter values clip at 1280 px. Follow up at visual review. |
| D02 | V1 references mapped below, including shell, directory and dialog states. Owner acceptance remains pending. |
| D03 | Chromium replayed enhanced and native floor controls. Edge verified the enhanced neutral option and Escape behavior. Firefox/WebKit and other native states remain open. |
| D04 | Local icon is wired in the base template and served under static files. Verify its visual appearance in a normal headed tab during owner review. |
| D05 | Translation and language switching await a separate scope decision. |
| D06 | Persistent notifications await a separate scope decision. |
| D07 | Audit UI and comprehensive audit trail remain for Phase 13 scope and security review. |
| D08 | System configuration UI awaits a separate scope decision. |
| D09 | Floor inventory implemented. Prototype-only physical geometry, scheduling and reports remain outside the milestone. |
| D10 | Availability parity across selectors, dashboards and directories remains for Phase 13. |
| D11 | End-to-end manual CSV/XLSX import replay remains for Phase 13. |
| D12 | Owner-led end-to-end demonstration remains pending. |
| D13 | Booking deadline scheduling awaits production setup. |
| D14 | Assignment deadline scheduling awaits production setup. |
| D15 | Import processing and cleanup scheduling await production setup. |
| D16 | Authentication and claim rate limiting remain for Phase 13. |
| D17 | Temporary credential expiry remains a policy decision. |
| D18 | Claimed-account recovery awaits a separate scope decision. |
| D19 | Individual credential issuance audit remains for Phase 13. |
| D20 | Inconsistent legacy account state reconciliation remains for Phase 13. |
| D21 | Session invalidation across restriction and restoration remains for Phase 13. |
| D22 | In-flight administrator revocation and locking review remains for Phase 13. |
| D23 | Cross-module authorization and locking audit remains for Phase 13. |
| D24 | Cross-role institutional ID database guarantee remains for Phase 13. |
| D25 | Cross-identifier collisions remain for Phase 13 security review. |
| D26 | Legacy import dry-run locking review remains for Phase 13. |
| D27 | Individual and bulk receipt behavior covered by existing tests. Production HTTPS, logging, CSP, TTL, re-authentication and encryption-key review remain for Phase 13. |
| D28 | Browser replay used a test mirror for pinned assets. Offline production serving remains open. |
| D29 | Cross-role end-to-end acceptance and denial replay remain for Phase 13. |
| D30 | Production deployment, recovery, observation and operating procedures remain for Phase 13. |
| D31 | Derived manager/staff role views and public/claim layout have their own render evidence below. Keep the recorded role and state limits. |
| D32 | Compared the original discovery reference to the populated dated Django building cards. |
| D33 | Chromium replayed representative keyboard, mobile reflow, native fallback and actual 200% zoom. Complete the wider matrix and spoken verification before closure. |
| D34 | V10 captured administrator and student dashboard variants and compared their composition with V1/V3. Owner review remains pending. |
| D35 | Standalone Accounts directory awaits a separate scope decision. |
| D36 | Compared V4 booking and V7 individual/group layouts to populated room-level selection and summary. |
| D37 | V10 repeated native accommodation fallback and 200% overlay checks. Historical People/import workflow breadth remains open. |
| D38 | Dedicated spoken screen-reader output remains open. Use the manual replay below. |
| D39 | V4 references mapped to V10 directory, edit and upload captures, with two unsupported Accounts references recorded. |
| D40 | Scoped inventory, commitment visibility, pagination and privacy checks performed. Cross-role inventory parity remains in D10. |
| D41 | Country change repopulated the region control and timezone search was exercised in the campus dialog. Building dual-submit replay remains open. |
| D42 | Local PostgreSQL runs used isolated serial execution. Production recovery characterization remains Phase 13. |
| D43 | Actual Chromium 200% tested open building filter and right bed drawer. Dedicated spoken verification remains open. |
| D44 | Test environment disk capacity remains a Phase 13 concern from V6. |
| D45 | Booking remains room-level and allocation services select beds. V9’s inspector is read-only. |
| D46 | V7 discovery and selection/summary visually compared and student booking ticket replayed. Screen reader and full strategy browser replay remain open. |
| D47 | Student accommodation and role-specific housing views use derived compositions. Captured an occupied student residence, populated transfer queue and two-location manager comparison. Owner review remains pending. |
| D48 | Native floor picker and canonical bed detail confirmed with JavaScript disabled. Broader lifecycle fallback and spoken review remain open. |

## PostgreSQL and static checks

- Focused PostgreSQL layout, component, inventory and booking workflow run passed **43 tests**.
- Django system check, migration dry run, JavaScript syntax and Git whitespace checks passed.
- Complete PostgreSQL regression passed **1,333 tests** in 721.975 seconds (exit 0). Ran once with the repository virtual environment using `python manage.py test --parallel 1 --noinput` and a dedicated PostgreSQL test database. The transcript is `postgresql-regression.txt` in the external evidence directory.
