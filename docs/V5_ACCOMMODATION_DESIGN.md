# V5 accommodation hierarchy and inventory

V5 started at `45d0be6392375cfe5f933b7e076d1c5c09dc4bdc` on `feature/frontend-rebuild`. The implementation follows the attached V5 delivery brief and the repository's [frontend design](FRONTEND_DESIGN.md). CampusDorm's Django models, selectors, forms, services and policies supply the information and permissions.

## Route and component coverage

| Routes | V5 treatment |
| --- | --- |
| University list and existing forms | Existing directory, timezone, filtered Campuses link, dialogs and protected lifecycle and delete operations |
| Campus list, detail, create and update | Joined directory with linked institution, location and UTC offset. Detail links to scoped buildings. Shared modal fields retain editable geography and the locked university on edit |
| Building list, detail, create and update | Scoped directory with real gender policy, population, allocation strategy and physical bed counts. Detail groups inventory and configuration and links to scoped floors. Building creation retains Save and Save and set up |
| Floor list, detail, create and update | Linked building, effective configuration, room limit, floor status and restriction. Floor detail includes the read-only room and bed overview and the paginated room table |
| Room list, detail and create | Floors remain directly linked. Configured limits and physical counts have distinct labels. Create opens the ordinary dialog. The existing update route uses the signed reconfiguration workflow |
| Bed list, detail, create and position update | Condition, reservation, check-in and open holds appear independently. Rooms link back to the floor. Create and position changes use the shared dialog. Condition and restore actions retain their existing confirmations |
| Bed configuration list, detail, create and update | The shared directory and dialog show actual limits and status. Authorized catalog detail retains counts for defaults and overrides. Activation and deactivation retain their existing confirmation |
| Building setup and floor-specific generation | Dedicated forms with plans based on actual capacity and policy-scoped choices. The setup snapshot and service limits still govern writes. Zero rooms remains valid in building setup |
| Floor restriction and override, room override removal and reconfiguration | Dedicated forms or existing confirmations. Reconfiguration presents inheritance and the signed impact, with affected bed codes and condition. A blocker removes the confirm control. Clearing a room override preserves physical bed records |

The shared directory panel, toolbar, pagination, small status badges, record links, form field layouts and modal footer apply to the accommodation route families through common templates. Same-page forms use the shared workspace controller. Origin validation accepts the applicable directory or exact record or parent detail and retains its query. The original view performs the read when redisplaying errors. Prefixes keep dialog fields distinct from filters and other forms. CSRF, scoped parent choices, the authorization check on each request and the ordinary Django POST continue to govern mutations.

## Inventory semantics and query shape

Physical inventory counts exclude retired beds. The configured limit comes from the room override, then the floor override, then the building default. Bed condition describes the physical record. Reservation and check-in come from assignment status, while a hold stays open until it closes. A physically available bed can be unavailable for operational reasons.

Floor tiles use priority Occupied, Reserved, Held, Unavailable and Uncommitted. Uncommitted requires the shared operational-position selector and the absence of current assignments and open holds. The selector checks active ancestors, the floor condition and restriction, and the effective configuration position. Tile links expose the underlying condition and commitments in their accessible names, with detailed flags on the authorized bed page. The grid includes retired records. It contains no resident names, identifiers or contacts.

The floor page counts and fetches up to 25 scoped rooms, with the bed records for that page fetched in one prefetch. Correlated EXISTS expressions evaluate reservation, occupancy, hold and operational position against each bed row. The room table and building directory derive physical counts with filtered aggregates. Related hierarchy and effective configuration records are joined. The synthetic PostgreSQL preview measured seven queries for a complete administrator floor response with either one room or three rooms. The regression compares complete rendered floor requests with one room and 26 rooms and asserts equal query counts. It also checks both pages and the alternate room table. These checks cover query growth within a page. Pagination totals and the aggregated directory counts still depend on the size of the scoped dataset.

Global administrators navigate the institution hierarchy. Managers and staff enter through their assigned building and see its inventory. Existing policies determine configuration versus operations privileges. Students and limited accounts are denied the administrative routes and modal fragments. A student-specific inventory or eligibility journey remains V7.

## Reference comparisons

| References | Observed comparison |
| --- | --- |
| V5-01 and V5-07, campus directory | Both surfaces use a compact title and Add, with the toolbar and count joined to the table. The render includes the real university and geography, explicit filters and a current UTC offset |
| V5-02 and V5-08, campus edit | Both use a centered two-column desktop dialog with the footer anchored below the fields. The Django form needs a scrollable body for its geography, manual fallback and searchable timezone. At 390 px it becomes one column |
| V5-03 and V5-05, floor directory | The rendered rows preserve the parent filter, calm separators, status chips and right-aligned actions. Floor numbers and genuine configuration and restriction data stand in for prototype labels |
| V5-04, bed edit and directory | The same shared compact dialog supports position changes, with physical condition and housing commitments shown separately in the directory. The real position form has a smaller field set |
| V5-06, floor inventory | Its state-oriented inspection guides the linked room blocks and text-labelled bed tiles. The rendered floor page supplies grid/table navigation and opens the existing authorized bed detail |
| V5-09, building directory | Shared table density and a restrained status column echo the reference. Policy and physical beds derive from the scoped building records |
| V1-08 and V1-09, confirmation and feedback | Protected operations retain the established confirmation and current lower-left feedback. The example toast location in the reference predates the current shared placement |

The 1280 and 1440 Chromium renders were compared after scaling the private originals to comparable displayed widths. The source package, side-by-side comparisons and evidence are outside Git. No dedicated room-directory, setup or mobile design was supplied, so those compositions follow the existing CampusDorm rules and their Django workflows.

## Screenshot index

The external index is `V5-screenshot-index.md`. Captures are named by surface and viewport.

| Evidence | Screenshot filenames |
| --- | --- |
| Campus directory, dialogs and fallback | `v5-campus-1280.jpg`, `v5-campus-1440.jpg`, `v5-campus-edit-1440.jpg`, `v5-campus-add-1440.jpg`, `v5-campus-add-390.jpg`, `v5-campus-suggestion-1280.jpg`, `v5-campus-timezone-search-1280.jpg`, `v5-campus-validation-1280.jpg`, `v5-campus-standalone-390.jpg` |
| Hierarchy and catalog | `v5-building-1440.jpg`, `v5-building-detail-1440.jpg`, `v5-floor-1440.jpg`, `v5-room-1440.jpg`, `v5-room-detail-1440.jpg`, `v5-bed-1440.jpg`, `v5-bed-detail-1440.jpg`, `v5-bed-reserved-1280.jpg`, `v5-bed-configuration-1440.jpg` |
| Floor inventory | `v5-floor-detail-1440.jpg`, `v5-floor-detail-390.jpg`, `v5-floor-table-390.jpg`, `v5-floor-mixed-collapsed-1280.jpg`, `v5-floor-mixed-grid-390.jpg`, `v5-floor-empty-1280.jpg` |
| Generation and review | `v5-setup-1440.jpg`, `v5-setup-stale-1440.jpg`, `v5-generate-1440.jpg`, `v5-review-1440.jpg`, `v5-impact-1440.jpg`, `v5-impact-blocked-1280.jpg` |
| Protected operations and earlier checkpoints | `v5-bed-position-1440.jpg`, `v5-bed-condition-blocked-1440.jpg`, `v5-dashboard-regression-1440.jpg`, `v5-staff-dialog-regression-1440.jpg`, `v5-import-history-regression-1440.jpg` |
| Role boundaries | `v5-floor-manager-390.jpg`, `v5-floor-staff-390.jpg`, `v5-floor-student-390.jpg` |
| Side-by-side | `v5-compare-V5-01.jpg`, `v5-compare-V5-02.jpg`, `v5-compare-V5-03.jpg`, `v5-compare-V5-04.jpg`, `v5-compare-V5-06.jpg`, `v5-compare-V5-09.jpg` |

## Verification and deferred acceptance

- Chromium used fictional records in a separate PostgreSQL database. It rendered 1280 × 800 and 1440 × 900 desktop views with expanded and collapsed sidebar, and 390 × 844 mobile views. The checked captures fit their document width. Campus testing included changing country and region, selecting a city, explicitly accepting the timezone suggestion, searching Shanghai and UTC+8, pressing Escape, reopening and submitting a bound location error. A separate mobile capture exercised the direct form with page JavaScript disabled.
- Browser verification included five actual inventory labels, empty and populated floors, overview/table switching, a bed detail link, scope checks for manager, staff and student, room generation, floors-only setup, stale setup rejection, a protected bed condition change, and both available and blocked reconfiguration reviews. Chromium also rendered the V3 administrator dashboard, the V4 staff add dialog and import history. PostgreSQL tests cover signed reconfiguration replay. Floor inventory captures contain no resident identities.
- The first sandboxed PostgreSQL attempt could not open the loopback connection. A later broad run started against an intermediate checkout with malformed template encoding. The two affected files were converted to UTF-8 before the acceptance runs.
- The focused serial PostgreSQL run for accommodation, university and core passed 86 tests in 55.829 seconds. The cross-app focused run passed 191 tests in 261.500 seconds, including account, allocation, booking and campus placement coverage. The full PostgreSQL regression passed all 1,325 tests in 1,445.270 seconds with one worker, four tests above the V4 baseline.
- Django's system check, the PostgreSQL migration dry run, JavaScript syntax checks and Git's whitespace check passed. The migration dry run reported no changes.

All commands ran in the repository Python environment against dedicated local PostgreSQL test databases.

```powershell
.\venv\Scripts\python.exe manage.py test apps.accommodations apps.university apps.core --noinput --parallel 1 --keepdb
.\venv\Scripts\python.exe manage.py test apps.accommodations apps.university apps.core apps.accounts apps.assignments.tests.AllocationWorkflowTests apps.bookings.tests.BookingWorkflowTests apps.profiles.tests.test_campus_assignment_directory --noinput --parallel 1 --keepdb
.\venv\Scripts\python.exe manage.py test --noinput --parallel 1 --keepdb
```

Screen-reader testing, 200% browser zoom, production load characterization, and a full browser replay of the V4 import pipeline remain pending. D09 is satisfied for the authorized, read-only floor inventory slice. D10 still needs broader product acceptance across housing workflows and later milestones.
