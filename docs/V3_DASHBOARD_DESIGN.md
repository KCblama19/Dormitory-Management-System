# V3 role dashboard implementation

V3 starts from `568a25c0de46f607f22ec954a591a01765febcf5` on `feature/frontend-rebuild`. The supplied implementation specification defines dashboard acceptance. Its reference index maps the six dashboard images and the V7 discovery image. All seven were reviewed before editing. The checkout calls its working design specification [FRONTEND_DESIGN.md](FRONTEND_DESIGN.md).

## Role layouts

| Role | Reading order and actions | Design basis |
| --- | --- | --- |
| Student | Personalized header with institutional ID and academic campus. One primary action follows the current stay, booking, actionable invitation or profile state. Accommodation and four metrics precede housing actions and the existing application and invitation previews. | Direct desktop expanded, collapsed and mobile references for the empty accommodation state. Housing actions replace the prototype notification panel. Active states adapt the same composition. |
| Building manager | Assigned building and campus-local date, review shortcut, two inventory and work rows, building capacity beside a decision and assignment follow-up column. Deadlines and administrative proposals have separate previews. | Derived from the shared split layout. Review and confirmation are visible alongside extensions, checkout and eligibility work. Open transfers and overdue reservations keep their existing meanings. |
| Building staff | Assigned building and campus-local date, shortcut to arrival reservations, four task metrics, assignment work beside booking and allocation queues. Capacity and deadlines support the main work. | Derived from the shared split layout. Booking review and confirmation counts indicate work waiting on managers. Staff keep their existing preparation and assignment destinations. |
| Administrator | Two five-metric rows, capacity and booking pipeline beside scoped queue links, followed by campus and building comparisons, institutional totals and shortcuts. | Direct V1 layout reference at desktop and mobile. A labelled capacity bar and grouped comparisons take the place of the illustrative floor map and chart panels. Operational work replaces the desk schedule and sample audit activity. |

The account type, identifier, status and activation remain in a disclosure below the dashboard. The limited workspace uses the established account gate. All views retain the shared V2 shell, navigation and feedback. V3 introduces dashboard composition rules and reuses the existing metric, panel, status, button and link primitives.

## Metric definitions and scope

| Read | Definition and source |
| --- | --- |
| Current booking | An unclosed application owned by the student or an unclosed snapshot with their accepted consent, from `student_bookings`. Two matching rows are sufficient to identify multiple open requests. An expired unclosed single request reads “Closure pending.” Pending invitations stay separate. |
| Invitations | Count all the student's pending consents on unclosed requests awaiting student confirmation whose deadline is later than the response snapshot. The preview remains bounded to five and retains accepted and expired open invitations. |
| Transfers | Count pending and approved `TransferRequest` rows owned through the source assignment. An approved destination reservation leaves the checked-in source current until transfer completion. |
| Past stays | Count owned assignment segments with actual check-out. Reservations that never became stays are excluded. A completed transfer can create a historical stay segment. The linked assignment history retains its existing wider scope. |
| Bed inventory | Retain `bed_metrics` on bed rows with correlated checks for active assignments and open holds. Physical inventory excludes retired beds. Uncommitted positions use `operational_bed_positions` and exclude current commitments. Coverage and status counts can overlap. |
| Occupancy comparisons | Occupied divided by non-retired physical beds. Campus and building previews each use one grouped query with the headline definitions. Each shows up to five locations with bed records, ordered by case-insensitive name and ID. A zero denominator has an em dash and explanation. Directories provide the wider inventory. |
| Operational work | Counts reuse the actor-visible assignment queryset and `filter_assignment_work`. Arrivals include ordinary reservations through their campus-local grace deadline. Overdue uses the check-in deadline. Transfers are checked-in sources with open transfer work in the existing actor scope. |
| Booking and allocation work | Existing open booking review, allocation and administrative proposal filters remain separate. Preparation and confirmation include eligible linked plans before expiry. Upcoming previews use expiry then primary key and show deadlines in the relevant campus timezone. Past-deadline unclosed bookings remain counted as such. |

Profile readiness checks the same basic admission, housing eligibility and identity fields used by booking discovery, plus the current academic campus for the dashboard action. Actual room eligibility, dates and availability are evaluated by the existing workflow. The secondary panel retains the original room-search destination. Assignment extension and checkout details remain on the linked assignment view.

## Verification coverage

| Slice | Regression coverage | Rendered evidence |
| --- | --- | --- |
| Student | No academic campus, empty and active booking, pending and accepted invitation, past expiry, count beyond preview, ownership, query count, reservation, checked-in transfer and actual stay history | See the screenshot index below. |
| Manager and staff | Building scope, crafted query parameters, existing action permissions, queue count parity, active and limited accounts, operational inventory and campus-local deadlines | See the screenshot index below. |
| Administrator | Institution scope, retired and unavailable positions, chart denominator parity, commitment history and global authorized destinations | See the screenshot index below. |

## Screenshot index

Chrome captures use fictional data from existing service fixtures and a loopback Django live server. Desktop captures use 1440×900 and mobile captures use 390×844 except where specified. The browser used a test-only mirror of the version-pinned Bootstrap CSS, JavaScript and icons. Authentication used isolated Django test sessions. Screenshots and private reference images are outside Git.

| View | Local captures |
| --- | --- |
| Student reference states | [Expanded 1440×900](<C:/Users/abrah/.codex/visualizations/2026/12/11/01a26466-29e1-7bf0-96b2-d9a8d06d1419/V3-student-expanded.png>) · [Collapsed 1440×900](<C:/Users/abrah/.codex/visualizations/2026/12/11/01a26466-29e1-7bf0-96b2-d9a8d06d1419/V3-student-collapsed.png>) · [Expanded 1280×800](<C:/Users/abrah/.codex/visualizations/2026/12/11/01a26466-29e1-7bf0-96b2-d9a8d06d1419/V3-student-expanded-1280.png>) · [Collapsed 1280×800](<C:/Users/abrah/.codex/visualizations/2026/12/11/01a26466-29e1-7bf0-96b2-d9a8d06d1419/V3-student-collapsed-1280.png>) · [Mobile 390×844](<C:/Users/abrah/.codex/visualizations/2026/12/11/01a26466-29e1-7bf0-96b2-d9a8d06d1419/V3-student-mobile.png>) |
| Student accommodation and booking | [No academic campus](<C:/Users/abrah/.codex/visualizations/2026/12/11/01a26466-29e1-7bf0-96b2-d9a8d06d1419/V3-student-no-campus.png>) · [Pending application](<C:/Users/abrah/.codex/visualizations/2026/12/11/01a26466-29e1-7bf0-96b2-d9a8d06d1419/V3-student-pending.png>) · [Pending invitation](<C:/Users/abrah/.codex/visualizations/2026/12/11/01a26466-29e1-7bf0-96b2-d9a8d06d1419/V3-student-invited.png>) · [Accepted invitation](<C:/Users/abrah/.codex/visualizations/2026/12/11/01a26466-29e1-7bf0-96b2-d9a8d06d1419/V3-student-accepted.png>) · [Past deadline](<C:/Users/abrah/.codex/visualizations/2026/12/11/01a26466-29e1-7bf0-96b2-d9a8d06d1419/V3-student-expired.png>) · [Reserved](<C:/Users/abrah/.codex/visualizations/2026/12/11/01a26466-29e1-7bf0-96b2-d9a8d06d1419/V3-student-reserved.png>) · [Checked in](<C:/Users/abrah/.codex/visualizations/2026/12/11/01a26466-29e1-7bf0-96b2-d9a8d06d1419/V3-student-checked-in.png>) · [Approved transfer](<C:/Users/abrah/.codex/visualizations/2026/12/11/01a26466-29e1-7bf0-96b2-d9a8d06d1419/V3-student-transfer.png>) |
| Administrator | [Expanded](<C:/Users/abrah/.codex/visualizations/2026/12/11/01a26466-29e1-7bf0-96b2-d9a8d06d1419/V3-admin-expanded.png>) · [Collapsed](<C:/Users/abrah/.codex/visualizations/2026/12/11/01a26466-29e1-7bf0-96b2-d9a8d06d1419/V3-admin-collapsed.png>) · [Mobile](<C:/Users/abrah/.codex/visualizations/2026/12/11/01a26466-29e1-7bf0-96b2-d9a8d06d1419/V3-admin-mobile.png>) · [Occupied capacity](<C:/Users/abrah/.codex/visualizations/2026/12/11/01a26466-29e1-7bf0-96b2-d9a8d06d1419/V3-admin-occupied.png>) |
| Building manager | [Desktop](<C:/Users/abrah/.codex/visualizations/2026/12/11/01a26466-29e1-7bf0-96b2-d9a8d06d1419/V3-manager-desktop.png>) · [Mobile](<C:/Users/abrah/.codex/visualizations/2026/12/11/01a26466-29e1-7bf0-96b2-d9a8d06d1419/V3-manager-mobile.png>) |
| Building staff | [Desktop](<C:/Users/abrah/.codex/visualizations/2026/12/11/01a26466-29e1-7bf0-96b2-d9a8d06d1419/V3-staff-desktop.png>) · [Mobile](<C:/Users/abrah/.codex/visualizations/2026/12/11/01a26466-29e1-7bf0-96b2-d9a8d06d1419/V3-staff-mobile.png>) |
| Responsive and zoom | [1024×768](<C:/Users/abrah/.codex/visualizations/2026/12/11/01a26466-29e1-7bf0-96b2-d9a8d06d1419/V3-student-1024.png>) · [768×900](<C:/Users/abrah/.codex/visualizations/2026/12/11/01a26466-29e1-7bf0-96b2-d9a8d06d1419/V3-student-768.png>) · [375×812](<C:/Users/abrah/.codex/visualizations/2026/12/11/01a26466-29e1-7bf0-96b2-d9a8d06d1419/V3-student-mobile-375.png>) · [200% CSS zoom](<C:/Users/abrah/.codex/visualizations/2026/12/11/01a26466-29e1-7bf0-96b2-d9a8d06d1419/V3-student-zoom-200.png>) |

## Reference comparison and limitations

The comparisons align proportions by viewport width. The student originals are 2048×1280 on desktop and 944×2048 on phone. The administrator sources include full-page captures. The narrow 190-pixel administrator source supports composition review with limited fine typography detail.

- Student desktop retains the personalized heading, green action, roughly 65:35 split and four compact metrics. Mobile follows the same stacked reading order and two-column metrics. Next steps, account information and booking previews add real destinations and content. The single prominent action, UTC label and breadcrumbs account for content and spacing differences.
- Administrator retains both KPI rows and the broad capacity and narrow decisions columns. The pipeline now fills the space beneath the inventory panel without stretching it. Capacity comparisons use visible numeric values alongside the bars. The reference's additional illustrative modules change panel heights and overall document length.
- Manager and staff were compared against the same panel, metric, typography and spacing system. Management decisions and desk queues are visually distinct through reading order, headings and primary destinations. Staff inventory uses a width-aware grid to keep long labels readable.

The review covered color, type, spacing, icon clarity, copy, panel order and reflow. Platform font and icon shape differences and any later shell polish remain V9/V10 items. The 200% case used CSS zoom in Chrome. This is limited visual and keyboard coverage, with final visual acceptance reserved for the owner. The discovery reference is reserved for V7.

## Executed checks

| Command or check | Result |
| --- | --- |
| `python manage.py test apps.accounts apps.assignments apps.bookings apps.core --noinput --parallel 4` | 145 passed on PostgreSQL |
| `python manage.py test --noinput --parallel 4` | 1,319 passed on PostgreSQL in 378.066 seconds, up from the V2 baseline of 1,316 |
| `python manage.py test apps.accounts.tests.test_dashboard --noinput` | 14 passed on PostgreSQL after the layout refinements |
| `python manage.py check` and `python manage.py makemigrations --check --dry-run` | Passed. No schema changes detected |
| Chrome live-server walkthroughs | 2 passed. Captured 25 screenshots, checked viewport width and page errors, and exercised keyboard navigation, sidebar collapse, mobile drawer and role-specific links |
| `git diff --check` | Passed |

The first comparison showed unused space in the administrator inventory panel and narrow inventory labels on the staff dashboard. The refreshed screenshots show the booking pipeline beneath the capacity panel and wider staff inventory tiles. The browser run used a disposable PostgreSQL database, cleaned up after the live server exited.
