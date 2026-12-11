# Dormitory Management System — Frontend Functional Inventory

**Status:** Functional inventory through Phase 12 with Visual Milestone V2.
**Branch:** `feature/frontend-rebuild`  
**Baseline:** `be2ea01` (98 existing tests passed); two subsequent routing tests passed, full suite and commit pending verification.  
**Scope:** Django monolith; server-rendered templates, HTML5, Bootstrap, CSS and vanilla JavaScript.

## 1. How to use this inventory

This is an evidence-based starting point, not a claim that every workflow works. A registered route establishes an entry point, not authorization, rendering or service correctness. A template marked missing means absent from the supplied tracked root template listing; app-local or untracked templates have not been ruled out. Verify exact view context, form fields, policy checks and service signatures at the start of each module. Mark a workflow complete only after its authorized happy path, error paths, and relevant denial cases have been tested.

## 2. Workflow inventory

| Area | Existing entry points / operations | Integration action |
|---|---|---|
| Accounts — public | Landing, login, POST logout, three-stage account claim | Review current pages, secure next redirect, claim state and error handling; verify actual claim redirect. |
| Accounts — admin | Individual provisioning and account claim for students and staff | Bulk profile import uses the same provisioning and claim services. |
| Profiles — bulk import | Global administrator CSV/XLSX mapping, durable preview and confirmation, PostgreSQL worker, owner-scoped reports and encrypted credential receipts, and import history | Run the worker and payload cleanup commands with a dedicated credential key. See [Bulk profile import operations](BULK_PROFILE_IMPORT.md). |
| University | Directory, create, edit, activate, deactivate and guarded delete | Global administrators can configure an optional IANA default timezone for future campuses and open the university's filtered campus directory. |
| Academic years | List, create, update, activate, deactivate, set current | Administrators manage academic years and their status. |
| Student profiles | Directory, provisioning, own profile, profile corrections, admission, eligibility and account lifecycle | Profile readiness links to authorized management or read-only sections. Student ID belongs to Student. |
| Staff profiles | Directory, provisioning, own profile, corrections, role and building responsibility, lifecycle | Administrators manage institutional roles and transfers. Managers' delegated operations are building-scoped. Staff ID belongs to Staff. |
| Academic catalog | Degree, department, major and program management | Dedicated administrator routes and forms preserve referenced academic records. |
| Enrollments | Directory, detail, creation, corrections, lifecycle, primary designation and progression | Administrators can start from a student profile. Students can open and review their own current and historical enrollment records. |
| Campus placement | Directory, detail, creation, transfer, end and actual arrival | Administrators can start from a student profile. Students can review their own current and historical placements. |
| Accommodation — campus | Filtered directory, detail, create, edit, activate and deactivate | Global admin only. Local GeoNames location choices and manual fallback; IANA timezone suggestions and optional university default. Existing commitments protect saved campus timezone changes. |
| Accommodation — building | Directory, detail, create, consolidated edit, activate, deactivate and bulk setup | Administrators and the assigned manager can generate new floors, rooms and beds together. See [Campus and building setup](ACCOMMODATION_SETUP.md). |
| Accommodation — floor | Directory, detail, create, edit, status, restrictions and configuration overrides | Clearing restrictions preserves floor status. Action-specific permissions apply. |
| Accommodation — room | Directory, detail, single creation, atomic generation of up to 10 rooms, reviewed reconfiguration and clearing overrides | Room creation generates physical beds. Reconfiguration identifies excess beds and protects commitments. Inherited limit changes retain physical beds. |
| Accommodation — bed | Directory, detail, add when a position is free, position update and operational status | Inventory distinguishes physical condition, reservation, occupancy and booking hold. Restore applies to out-of-service beds. Retired beds can return through reviewed room expansion. |
| Accommodation — bed configuration | Directory, detail, create, edit, activate and deactivate | Global administrators own catalog mutations. Active building workers can read the catalog, and managers can select active local overrides. |
| Allocation | Filtered queue/history, details, automatic individual/group, recommended prepare/refresh/confirm, manual prepare/revise/approve, reject/cancel and withdraw member | Building strategy is configurable by an administrator or assigned manager. Student candidates are scoped to the building's campus and filtered by the supplied check-in date. Booking-origin records are read-only in this workspace. |
| Assignment | Current and historical directory, assignment details, housing schedule and lifecycle summaries | Administrator, assigned building worker or student owner access. Phase 11 adds role-scoped lifecycle forms, work filters and request history. |
| Transfer | Request, decide, complete, request cancellation, cancel | Access from assignment detail. Approval reserves the destination and completion closes the source. Global administrators own cross-building moves. |
| Booking — student | List, detail, create solo/group, withdraw, respond to invitation | Dated discovery, separate applications and invitations, hold and consent history, and own reservation links. |
| Roommate groups | Paginated list, create, view and edit a planned roster | Active students with a profile use **Roommate groups** in the workspace. Groups are visible and editable only to their organizer. |
| Booking — staff | Building queue/detail, approve/reject, prepare, confirm, confirm group | Scoped building queues and history. Staff can prepare solo proposals. Managers and administrators review and confirm. |
| Booking periods | List, create, update by building | Campus-local windows, building-scoped reads, manager and administrator edits. |
| Dashboard | Shared Overview for students, building staff, building managers and global administrators | Each role sees its permitted work and records. Building metrics use assigned building scope. |
| Core | Shared policies, locking, forms, exceptions; no independent UI | Reuse existing implementations; test security and concurrency boundaries. |

### Visual Milestone V1

V1 applies the CampusDorm workspace to the Phase 12 workflows. The administrator overview, student directory, university form and guarded deletion demonstrate the shared patterns. Supported routes retain their existing policies and domain outcomes. See [CampusDorm visual system](BASE44_VISUAL_SYSTEM.md) for the reference comparison, timezone display and deferred scope.

### Visual Milestone V2

The public and signed-in layouts share CampusDorm control sizing, buttons, validation and lower-left operation feedback. Directory filters share one responsive treatment across people, accommodation, university, academic, assignment and import routes. Booking sections use the shared linked summary strip. Campus and university timezone forms use a searchable picker backed by their native IANA select. Sign-in and the existing three-stage account activation flow use the same styles.

See the [component adoption matrix](BASE44_COMPONENT_ADOPTION.md) and [visual verification](BASE44_VISUAL_SYSTEM.md#v2-verification).


### Phase 7 operating boundaries

- Start at **Institution → Universities** and use the campus count link. Follow campus → building → floor → room → bed. Set up an active bed configuration before adding a building. Building workers start at **Accommodation → My building**.
- Existing campus, building and floor lifecycle services protect references. Physical hierarchy records have no permanent-delete workflow. The university's guarded delete remains available.
- A configuration sets a per-room limit. Current physical count comes from non-retired beds. Changing inherited limits keeps physical inventory in place. To expand or retire beds, review the impact on an individual room.
- Grace days belong to allocation and assignment records. The inventory distinguishes physical condition and commitments. The allocation service validates student eligibility and bookability.
- Browser checks used fictional PostgreSQL data. At 1440 px the admin created a room from its floor and inspected both generated beds. A manager saw an over-capacity error with the entered count retained. At 390 px a staff member opened, dismissed and confirmed a floor maintenance dialog by keyboard and button, then inspected the horizontally scrollable bed table.
- Phase 7 provides shared directory, record, form and inventory templates in `templates/accommodation/`. The original missing-template audit below records the historical baseline for other areas.

### Phase 8 demonstration and boundaries

- Edit a building and choose its allocation strategy. In **Accommodation → Allocations**, select that strategy, choose the building and find a student who has an eligible campus placement on the expected check-in date. Automatic allocation creates reservations immediately. Recommended and manual proposals require review by the assigned manager or a global administrator.
- Open the resulting assignment from the request or from **Accommodation → Assignments**. Students use **My accommodation** for their own current records and history.
- Migration `accommodations.0003_canonical_manual_strategy` converts legacy building values to `MANUAL`. Existing requests retain their saved strategy, including pending booking proposals. Booking operations stay within Booking.
- Phase 8 also installs offline GeoNames reference data and bulk setup. See [Campus and building setup](ACCOMMODATION_SETUP.md) for optional university defaults, data preparation, fallback and generation limits. Phase 9 through Phase 13 remain separate.

### Phase 9 demonstration and boundaries

- Open **Roommate groups**, create a group by entering the other students' exact institutional numbers, then open the group from the list to review or edit the roster. The organizer is included automatically. Group names, member counts and creation dates appear in the list.
- Saving a planned roster sends no invitations and creates no bookings, holds or assignments. Booking submission snapshots the roster for participant consent. Later roster edits apply to future submissions. Phase 10 adds booking submission, invitation responses, and allocation confirmation.
- Five focused PostgreSQL tests in `apps.bookings.tests` cover create/edit, exact identifiers and deduplication, invalid and atomic edits, organizer and role scope, login, CSRF, data exposure and the real booking snapshot and consent service. Roster and booking lock paths were unchanged.
- Chrome smoke coverage with fictional PostgreSQL data spans desktop at 1440 px and mobile at 390 px. It includes sign-in, the empty list, keyboard submission, validation and input retention, group creation, mobile sidebar navigation, roster editing and return to the list.

### Phase 11 demonstration and boundaries

- Open **Assignments** as a building worker or administrator, or **My accommodation** as a student. Use **Current**, **History**, and the operational **Lifecycle work** filter. The assignment detail shows available transitions and permitted source and destination links.
- See [assignment operations](ASSIGNMENT_OPERATIONS.md) for the role walkthrough, campus-local deadline command, and deployment scheduling. Checkout approval and termination require resolution of any open transfer. Migration `assignments.0003_allow_transfer_cancellation_request_reason` preserves reasons before and after staff resolution or destination expiry.
- PostgreSQL lifecycle coverage includes ordinary and early arrival, campus deadlines, extensions, review flags, checkout and termination, guest and scoped authorization, booking-held destination beds, cross-campus academic placement, and independent-connection contention. Chrome checks at 1440 px and 390 px covered staff check-in, keyboard approval of early check-in, student checkout and manager resolution, a student transfer through manager completion, and linked mobile history.

### Phase 12 dashboard coverage

| Workspace | Overview and drill-down |
| --- | --- |
| Student | Profile readiness link, current campus and accommodation, bounded booking and invitation previews from saved participants, organized roommate groups and history |
| Building staff | Assigned building, campus-local date, bed and assignment counts, arrivals and transfer work, booking and allocation queues, and personal profile |
| Building manager | Building scope with lifecycle review queues, administrative and booking proposal statuses, and booking periods |
| Global administrator | Organization totals across all statuses, system-wide housing and work counts, and institution, people, academic placement and bulk-import links |

- Physical inventory counts non-retired bed records. Uncommitted availability excludes unusable hierarchy and positions, active assignments and holds that have yet to close. Some legacy inventory views use narrower availability definitions.
- Assignment work counts use the directory's campus-local filters. Booking review and allocation queue counts include past-deadline open records and identify that subset. Overview does not process deadlines.
- PostgreSQL verification passed 1,307 tests with four workers. Focused dashboard and authentication checks passed 24 tests, and workspace navigation passed 23 tests.
- Chrome smoke checks with fictional PostgreSQL data covered student and building staff dashboards at 390 px in empty and populated queue states, and populated manager and administrator dashboards at 1440 px. The mobile staff check followed the review queue by keyboard and returned to Overview. The checked dashboards had no horizontal page overflow.
- See [Functional walkthrough](DEMO_WALKTHROUGH.md) for the fictional four-role demonstration.

## 3. Template inventory

Seven tracked root templates and two tracked CSS assets were listed. Of 85 distinct literal `template_name` paths recovered, six are present in that listing, 79 absent; six of the absent paths are from the apparently legacy `apps/accommodations/views.py`. Excluding those six leaves 73 absent literal paths. Eight additional multiline accommodation declarations could not be resolved from `git grep` output. Do not treat these counts as a page target: several routes may share templates, and some views may render templates by other means.

Legend: **Present** = listed in tracked root templates; **Pending** = absent from listing; **Legacy review** = reference in flat accommodation views module not used by supplied route imports. All statuses require module-level validation.

### Public landing

| Template path (relative to `templates/`) | Status |
|---|---|
| `landing_page.html` | Present |

### Accounts

| Template path (relative to `templates/`) | Status |
|---|---|
| `accounts/claim_account.html` | Present |
| `accounts/dashboard.html` | Present |
| `accounts/login.html` | Present |

### Profiles

| Template path (relative to `templates/`) | Status |
|---|---|
| `profiles/academic_year/form.html` | Present |
| `profiles/academic_year/list.html` | Present |
| `profiles/academic_catalog/` | Present, with separate list and form entry points |
| `profiles/campus_assignments/` | Present, with directory, detail and operation-specific forms |
| `profiles/enrollments/` | Present, with directory, detail and operation-specific forms |
| `profiles/staff/` | Present, with directory, detail, provisioning and edit templates |
| `profiles/students/` | Present, with directory, detail, provisioning and edit templates |
| `profiles/imports/` | Present, with configuration, upload, mapping, review, results and history |

#### Profiles closure coverage

| Journey | Verification |
|---|---|
| Student readiness, enrollment and campus placement | PostgreSQL view, form, lifecycle and authorization tests. Chrome checked administrator scoped creation and cancel, student read-only readiness navigation, and current enrollment detail and return. |
| Staff directory and building responsibility | PostgreSQL staff scope and lifecycle tests. Chrome checked a manager's own-building directory and staff detail, plus an ordinary staff member's self-profile. |
| Catalog, provisioning, claim and bulk import | Profiles regression covered catalog operations, protected references, onboarding, and the administrator import workflow and its owner-scoped results. The personal bulk-import walkthrough remains deferred. |

Phase 6.12 verification on PostgreSQL passed 1,141 Profiles tests and 1,239 full regression tests. Django's system check and migration consistency check passed.

### Accommodations at the initial audit

| Template path (relative to `templates/`) | Status |
|---|---|
| `accommodation/bed/bed_confirm_operation.html` | Pending |
| `accommodation/bed/bed_detail.html` | Pending |
| `accommodation/bed/bed_form.html` | Pending |
| `accommodation/bed/bed_list.html` | Pending |
| `accommodation/bed/bed_position_form.html` | Pending |
| `accommodation/bed_configuration/bed_configuration_list.html` | Pending |
| `accommodation/bed_configuration_list.html` | Legacy review |
| `accommodation/bed_list.html` | Legacy review |
| `accommodation/building/building_confirm_operation.html` | Pending |
| `accommodation/building/building_detail.html` | Pending |
| `accommodation/building/building_form.html` | Pending |
| `accommodation/building/building_list.html` | Pending |
| `accommodation/building_list.html` | Legacy review |
| `accommodation/campus/campus_confirm_operation.html` | Pending |
| `accommodation/campus/campus_detail.html` | Pending |
| `accommodation/campus/campus_form.html` | Pending |
| `accommodation/campus/campus_list.html` | Pending |
| `accommodation/dashboard.html` | Legacy review |
| `accommodation/floor/floor_confirm_operation.html` | Pending |
| `accommodation/floor/floor_detail.html` | Pending |
| `accommodation/floor/floor_form.html` | Pending |
| `accommodation/floor/floor_list.html` | Pending |
| `accommodation/floor/floor_restriction_form.html` | Pending |
| `accommodation/floor_list.html` | Legacy review |
| `accommodation/room/room_detail.html` | Pending |
| `accommodation/room/room_form.html` | Pending |
| `accommodation/room/room_list.html` | Pending |
| `accommodation/room_list.html` | Legacy review |

### Assignments

| Template path (relative to `templates/`) | Status |
|---|---|
| `assignments/allocation_request_detail.html` | Phase 8 request details and member outcomes |
| `assignments/allocation_request_list.html` | Phase 8 queue and history |
| `assignments/allocation_prepare.html` | Phase 8 automatic, recommended and manual preparation |
| `assignments/manual_row.html` | Phase 8 manual student and bed formset |
| `assignments/allocation_action.html` | Phase 8 refresh, revision, approval, rejection, cancellation and withdrawal |
| `assignments/assignment_detail.html` | Phase 11 detail with permitted actions, deadlines and history |
| `assignments/assignment_list.html` | Phase 8 current and historical assignments |
| `assignments/lifecycle_form.html` | Phase 11 shared check-in, cancellation, extension, checkout, eligibility, transfer and termination forms |
| `assignments/lifecycle_history.html` | Phase 11 requests, decisions and authorized transfer links |

### Bookings

| Template path (relative to `templates/`) | Status |
|---|---|
| `bookings/staff/building_list.html` | Implemented |
| `bookings/staff/booking_decision.html` | Implemented |
| `bookings/staff/booking_detail.html` | Implemented |
| `bookings/staff/booking_period_form.html` | Implemented |
| `bookings/staff/booking_period_list.html` | Implemented |
| `bookings/staff/booking_queue.html` | Implemented |
| `bookings/student/booking_detail.html` | Implemented |
| `bookings/student/booking_form.html` | Implemented |
| `bookings/student/booking_invitation.html` | Implemented |
| `bookings/student/booking_list.html` | Implemented |
| `bookings/student/booking_withdraw.html` | Implemented |
| `bookings/student/roommate_group_form.html` | Present and verified on PostgreSQL |
| `bookings/student/roommate_group_list.html` | Present and verified on PostgreSQL |

### Shared foundation

| Asset | Status |
|---|---|
| `templates/base.html` | Present; inspect before reuse |
| `static/css/base.css` | Present; inspect before reuse |
| `static/accounts/css/claim_account.css` | Present; inspect before reuse |

### Unresolved multiline template declarations

Inspect these source locations during accommodation integration; the grep output only shows the assignment opening parenthesis.

- `apps/accommodations/views/bed_configuration/create_views.py:16`
- `apps/accommodations/views/bed_configuration/detail_views.py:11`
- `apps/accommodations/views/bed_configuration/update_views.py:17`
- `apps/accommodations/views/bed_configuration/update_views.py:127`
- `apps/accommodations/views/floor/operational_views.py:417`
- `apps/accommodations/views/floor/operational_views.py:581`
- `apps/accommodations/views/room/operational_views.py:49`
- `apps/accommodations/views/room/operational_views.py:176`

## 4. Authorization and navigation

Use existing BasePolicy and domain policies, not new frontend role logic. Account type ADMIN is global; STAFF is further classified by active staff profile and building role; STUDENT is scoped to own records and eligible workflows. Django `is_staff` is not the institutional staff role. Staff with missing/inactive/unassigned profiles must not gain building access. Verify permissions in views/services even when actions are hidden. One dashboard entry point with role-specific content is the proposed direction.

Policy files listed: `base.py`, `academic_policy.py`, `accommodation_migration_policy.py`, `accommodation_policy.py`, `account_policy.py`, `allocation_policy.py`, `assignment_policy.py`, `booking_policy.py`, `staff_policy.py`, `student_policy.py`, `transfer_policy.py`.

## 5. Outstanding issue register

| ID | Issue | Resolution |
|---|---|---|
| DMS-001 | Accommodation setup verification | PostgreSQL setup contention test and Chrome generation of six floors, 120 rooms and 240 beds. |
| DMS-002 | Allocation and assignment verification | PostgreSQL reservation contention and HTTP workflow tests, plus Chrome desktop and mobile checks. |
| DMS-003 | Booking and concurrency coverage | Phase 10 adds PostgreSQL workflow and contention tests. |
| DMS-004 | Duplicate/legacy model and view modules | Relevant module audit; no blind deletion |
| DMS-005 | Student identifier lookup (`student_id` versus `pk`) | Profiles integration |
| DMS-006 | Previous Codex AGENTS.md | Leave untouched by user request; define new conventions in Phase 3 |
| DMS-007 | Dependency manifest completeness unverified in fresh environment | Module audits |
| DMS-008 | Academic catalog management entry points | Profiles integration |
| DMS-009 | Assignment application not mounted | Targeted test passed; full-suite verification pending |
| DMS-010 | University URLconf absent | Institution workflow audit |
| DMS-011 | Individual account provisioning entry point unverified | Accounts/profiles |
| DMS-012 | Role-specific dashboards | Dashboard phase |
| DMS-013 | Login does not honor safe next destination | Accounts integration |
| DMS-014 | Password recovery route not exposed | Confirm MVP scope in accounts phase |
| DMS-015 | Administrative claim assistance workflow unverified | Accounts integration |
| DMS-016 | Missing/inactive/unassigned profile edge cases | Shared foundation and module audits |
| DMS-017 | Booking periods route shadowed | Targeted test passed; full-suite verification pending |
| DMS-018 | Building configuration routes commented out | Accommodation integration |
| DMS-019 | Room and bed generation routes unverified | Accommodation integration |
| DMS-020 | Organizer roster workflow | Phase 10 adds participant consent and signed roster review at submission. |
| DMS-021 | Booking period lifecycle | Phase 10 adds local-time lifecycle and deadline-command tests. |
| DMS-022 | Invalid assignment transfer import discovered on mounting | Latest checks passed; inspect actual diff before commit |
| DMS-023 | Core test package may conflict with standalone tests.py | Verify full-suite discovery before commit |

## 6. Definition of done for each workflow

- Registered URL resolves to intended view; authorized actors can reach it via navigation or contextual action.
- Templates render actual view data, support empty states, errors, invalid input, and success feedback; no placeholder actions or invented metrics.
- Mutations use POST and CSRF, with domain services enforcing rules. Unauthorized direct requests are denied; object scope is tested.
- Relevant happy path, invalid/denied operation, and critical concurrency tests pass on PostgreSQL.
- Update this inventory with actual template paths, tests and any remaining issue. Do not mark complete merely because a route or template exists.

## 7. Next phase

Bookings and reservation operations are covered in [booking operations](BOOKING_OPERATIONS.md) and [assignment operations](ASSIGNMENT_OPERATIONS.md). Dashboards and final acceptance are Phases 12 and 13.
