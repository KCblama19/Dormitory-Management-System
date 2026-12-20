# UAT-D2 directory interactions

Implemented on `feature/production-readiness` from checkpoint `26f037d1f36a5c4c2cfcb70cc4af8703c5d68956`. Owner visual acceptance is pending.

## Directory coverage

| Workspace | Interactions |
| --- | --- |
| Accommodation directories | GET filtering, scoped hierarchy choices, paginated results, row links and separate actions. Bed identity opens the existing inspection drawer. The separate View action opens the full detail page. |
| Students | Search and existing institutional and account filters. Campus and designated building lead the location cell, with enrollment as secondary information. Eligibility metrics open corresponding directory filters. |
| Staff | Search and role, assignment and account filters. Manager count opens the manager filter. Names remain links to the full staff records. |
| Assignments | Filters preserve current or historical scope, lifecycle work and applicable fixed building scope. Table rows open their records. Transfer rows open the housing requests section and retain their explicit lifecycle actions. |
| Allocation requests | Automatic filters apply in Queue and History. The canonical request link and explicit View action remain independent. |
| Booking reviews | Building and status tab remain scoped. Staff can open the drawer from the applicant, row or View details. Group rows show accepted consent counts. |
| Student bookings | Rows and View details reuse the booking drawer. Pending invitations retain their response route. |
| Operations dashboard | Occupied, reserved and held bed counts open the corresponding inventory subset. Assignment work metrics use their existing work URLs. A building's pending approval count opens its review queue. Institution-wide approvals remain informational because the queue is building-specific. |

## Interaction and query behavior

The opted-in GET forms use Django-rendered results. Changes to a select submit immediately and search waits 350 ms. Enter submits immediately. Requests cancel when their inputs change, and only the current response updates the page. The controller resets page numbers, updates browser history and restores field focus. It uses named controls so typing in the searchable select popup leaves the directory unchanged. Apply and canonical links support native navigation when JavaScript is unavailable.

Hierarchy choices originate in the existing scoped accommodation queries. Changing building or floor resets subordinate inputs, and the server validates submitted choices within scope. The bed directory and dashboard totals use the same inventory annotations. Pagination remains bounded. The read paths use related-record selection and database annotations for hierarchy labels, bed commitments and consent counts.

Record rows retain table semantics and canonical anchors. Their click handler excludes nested controls, text selection and modified clicks. Drawer failures expose the full record link. The native dialog handles Escape, explicit close and focus restoration.

## Changed files

- Accommodation scope and regression coverage in `apps/accommodations/views/base.py` and `apps/accommodations/tests.py`.
- Dashboard inventory and regression coverage in `apps/accounts/dashboard.py` and `apps/accounts/tests/test_dashboard.py`.
- Assignment filter scope in `apps/assignments/views/views.py`.
- Shared UI in `static/css/components.css`, `static/js/directory-filters.js`, `static/js/record-row.js`, `static/js/record-drawer.js`, `templates/layouts/workspace.html` and `templates/includes/metric.html`.
- Accommodation templates `templates/accommodation/directory.html` and `templates/accommodation/records_table.html`.
- Dashboard templates `templates/accounts/dashboard/capacity_metrics.html`, `templates/accounts/dashboard/inventory_metrics.html` and `templates/accounts/dashboard/staff_metrics.html`.
- Assignment templates `templates/assignments/assignment_list.html`, `templates/assignments/allocation_request_list.html`, `templates/assignments/includes/directory_filters.html`, `templates/assignments/includes/filter_actions.html` and `templates/assignments/includes/transfer_table.html`.
- Booking templates `templates/bookings/staff/booking_queue.html` and `templates/bookings/student/booking_list.html`.
- People templates `templates/profiles/students/list.html` and `templates/profiles/staff/list.html`.

## Verification status

- The regression started at the accepted UAT-D1 baseline passed 1,444 tests in 1,054.599 seconds against a disposable local PostgreSQL 18 cluster. Test-only MD5 hashing was used in the regression process.
- UAT-D2 Django checks, migration drift and Git whitespace checks passed. The final focused PostgreSQL run passed 162 tests in 176.304 seconds. It covered accommodation hierarchy, operations dashboards, booking workflows, allocation workflows and the student and staff directories.
- The complete local UAT-D2 PostgreSQL regression passed all 1,445 tests in 531.794 seconds, including migration and rollback coverage. Django used two workers with separate test databases and test-only MD5 hashing. Django destroyed both worker databases and the primary test database.
- Chrome captured seven directory views and the booking drawer with Bootstrap loaded at 1440, 1024, 768, 390 and 320 CSS pixels. Across the 40 baseline and 40 after captures, the directory pages stayed within one CSS pixel of their viewport widths. The baseline folder is `uat-d2-local/browser-host/screenshots` under the task visualization directory. These images used UAT-D1 templates and styles with the current local backend and fictional fixtures. The updated captures and one additional bed drawer image are in `uat-d2-local/browser-after-830449d2/screenshots`.
- The authenticated Chrome run verified changing building and floor, automatic filtering, page reset, debounced search and retained focus, enhanced select option search, indicator removal, clear filters, Back and Forward, bed drawer activation and Escape focus return, nested links, booking tab preservation, staff room scope, and Apply and detail navigation with application JavaScript blocked.
- Verification used semantic tables, named controls and keyboard checks in Chrome. A screen reader and an automated accessibility scanner were outside this run. The browser fixture used duplicate building names across campuses, multilingual campus text, multiple floors, enough beds to paginate, and both individual and group bookings.
- Schema and dependency files remain unchanged. The configured application, rehearsal and owner UAT databases were outside the verification environment.
- This report is included in the local UAT-D2 checkpoint, `Complete UAT-D2 directory interactions`. The historical account activation incident remains open.
