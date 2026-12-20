# Compact bed and frontend consistency acceptance

Baseline `fcab7d7d8bbfed51859d02e5492dbd5bad82cc9e` on `feature/production-readiness`. The owner screenshot supersedes the original reference's below-icon bed number placement. The tile uses the existing 44 × 44 CSS pixel footprint and a single local SVG with the position inside the mattress. Its separate corner indicator uses the existing Bootstrap icon font. The six semantic states retain their real inventory facts and readable accessible names, bed codes and tooltips. Floor map/table, dashboard preview, room inventory and student read-only room inventory share the component. Existing exact-bed selection and manual allocation controls retain their larger selection-oriented layouts and dynamic labels.

The primary accent tokens now govern applied filters and selected metric borders. Selected metrics keep a white surface, dropdown hover is neutral, and Clear uses the ghost button. The university filter toolbar is integrated into the shared directory panel. Dashboard selections, available-bed wording, existing inventory counts and filter routes are preserved. Duplicate enhanced-select applied-state tracking, duplicate compact filter CSS and duplicate floor legends were consolidated. Internal `UNCOMMITTED` and `uncommitted` identifiers and calculations remain in use.

## Chrome evidence

Fictional data only, using an isolated PostgreSQL 18.6 cluster. The 1280 × 800 CSS desktop and 390 × 844 mobile captures use 2× device scale.

- [Floor inventory and all six bed states](<C:/Users/abrah/.codex/visualizations/2026/12/20/01a29244-ac6d-7081-a477-ccb6f58bdc1a/compact-bed-tiles/floor-bed-tiles.png>)
- [Mobile bed tiles](<C:/Users/abrah/.codex/visualizations/2026/12/20/01a29244-ac6d-7081-a477-ccb6f58bdc1a/compact-bed-tiles/mobile-bed-tiles.png>)
- [Applied student filters](<C:/Users/abrah/.codex/visualizations/2026/12/20/01a29244-ac6d-7081-a477-ccb6f58bdc1a/compact-bed-tiles/applied-student-filters.png>)

Measured all six tiles at 44 × 44px on desktop and mobile. Verified SVG position text and semantic corner icons, bed drawer open/escape, floor table and room tiles, dashboard dependent selector rendering, university directory toolbar, campus/building/floor/room filters, student/staff multiple applied filters and selected metric appearance, Clear and native no-JavaScript applied selections and navigation. Mobile document width stayed within the 390px viewport.

The final focused staged-content regression passed 172 tests in 134.553 seconds, including the live Chrome fixture and existing query-growth, scoped access, reports and inventory checks. Django system check, JavaScript syntax and Git whitespace checks passed. The test used isolated test-only MD5 password hashing. The preceding run against the unrestricted working tree exposed an existing owner's unrelated account-status display change: a student directory test expects the administrative Active status and Authentication disabled text, whereas the owner-edited directory shows Disabled. That owner edit was preserved and excluded from the milestone commit. The final regression used the staged versions of the mixed directory and stylesheet files, so its passing result does not claim the unrelated working-tree failure was resolved. No application database was used.

## Changed files in this correction
- `apps/accommodations/inventory.py`
- `apps/accommodations/tests.py`
- `apps/accommodations/views/records.py`
- `apps/bookings/tests.py`
- `apps/reports/catalog.py`
- `static/css/base.css`
- `static/css/components.css`
- `templates/accommodation/bed_tile.html`
- `templates/accommodation/directory.html`
- `templates/accommodation/floor_inventory.html`
- `templates/accommodation/floor_inventory_table.html`
- `templates/accommodation/inventory_beds.html`
- `templates/accommodation/inventory_room_grid.html`
- `templates/accommodation/records_table.html`
- `templates/accounts/dashboard/administrator.html`
- `templates/accounts/dashboard/bed_inventory.html`
- `templates/accounts/dashboard/floor_workspace.html`
- `templates/accounts/dashboard/inventory_metrics.html`
- `templates/assignments/allocation_manual_workspace.html`
- `templates/bookings/student/current_inventory.html`
- `templates/includes/metric.html`
- `templates/profiles/staff/list.html`
- `templates/profiles/students/list.html`
- `templates/university/list.html`
- `docs/UAT_COMPACT_BED_FRONTEND_CONSISTENCY.md`
