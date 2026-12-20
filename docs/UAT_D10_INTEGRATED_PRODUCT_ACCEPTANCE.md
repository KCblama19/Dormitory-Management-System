# UAT-D10 integrated product acceptance

## Baseline and evidence

The branch was `feature/production-readiness` at `0c2764f1b835de0d296401b66898089376a6df87`. That commit added floor room generation to the record dialog after the D9.6 implementation at `20c8213`. D9.6 reported 1,495 passing tests. The owner approved the D9.6 contextual detail design. Existing edits to the landing template and seven untracked files were carried through the checkpoint. The acceptance run used PostgreSQL 18.6 and a new cluster in the task workspace, with independent regression and browser databases. The development database and `.env` were untouched.

The final implementation commit is `a3ddaa26e32d7a04f5572b862b645ae791b9a748`. The documentation commit containing this report follows it. Both commits are local.

Evidence combines source and requirements review, Django request and service tests with database assertions, and Chrome visits and interactions against a separately populated fictional database. Prior UAT reports establish design and workflow provenance. Their prior captures are identified as historical evidence in the traceability matrix.

## D10.1 requirements audit

The [requirements matrix](PRODUCT_REQUIREMENTS_TRACEABILITY.md) records the six D10 dispositions. The governing contracts are [A5 accommodation-first architecture](A5_ACCOMMODATION_FIRST_ARCHITECTURE.md), the [permission model](07_permission_model.md), the [state machines](05_state_machines.md) as superseded by exact-bed booking and D9, and the D1–D9.6 acceptance reports. Earlier academic and allocation mechanics are superseded where the accepted milestones changed them.

- The housing paths work with effective campus and building authorization independently of program enrollment. Booking periods themselves still carry a classification requirement for new periods. Removing it would change the existing scheduling contract.
- Exact-bed booking review and administrative allocation remain distinct. Student selection and group consent precede booking holds. Administrative method choice remains available independently of the building's recorded default, with role-specific approval.
- Explicit arrival and physical movement remain the points at which occupancy changes. Authorization, consent and reservations leave the existing physical assignment in place until an authorized lifecycle transition.
- The D9.6 accommodation routes lead to child records, scoped related sections, inheritance and a separate operational summary. The post-D9.6 floor action reaches the same generation operation by dialog and canonical URL.
- The desktop shell contains English and Chinese language labels and declares language switching unavailable. The configured interface is English. Verification can establish Unicode presentation and campus-local formatting. A Chinese interface remains absent.
- An independent booking-period switch still requires owner policy on the treatment of existing requests and holds. The reusable project-independent design guide remains deferred.

## D10.2 functional workflows and database evidence

The following table identifies current-run coverage. Browser views used a fictional university, multiple rooms and beds, an empty campus, student and staff accounts, a pending roommate invitation and an active reservation. HTTP and service tests used additional fictional database fixtures and assertions below.

| Area | Executed evidence |
| --- | --- |
| Institution and inventory | University through Bed creation, inherited and overridden configuration, generation and reconfiguration, maintenance/restriction, Map/Table parity, capacity and commitment totals, same-name cross-campus scope and retired positions. Representative tests include `HierarchyTests.test_admin_creates_hierarchy_from_university_through_generated_beds`, `test_contextual_room_inheritance_condition_and_zero_denominator` and `test_competing_setup_submissions_only_generate_one_inventory`. |
| People, placements and imports | Individual student/staff provisioning and credential flows, bulk mapping and updates, campus-scoped building alias selection, role and placement changes, and no-academic housing. `ProfileImportWorkflowTests.test_visual_location_matching_scopes_building_aliases_to_canonical_campus` exercises the same building alias under distinct campuses. `FreshHousingLifecycleTests.test_provision_claim_book_arrive_and_checkout_without_academic_placement_data` joins provisioning, exact-bed reservation and physical lifecycle. |
| Booking | Dated room discovery, exact solo selection, group invitation, unanimous consent, signed approval, rejection, withdrawal, expiration and legacy records. `BookingWorkflowTests.test_exact_approval_ignores_strategy_and_is_replay_safe` checks exact reservation creation. The group rollback test checks that a late failure leaves no partial reservations and preserves holds. Contention tests serialize consent versus withdrawal or expiry and approval versus withdrawal. |
| Administrative allocation | Automatic, Recommended and Manual paths, scoped rosters, proposals, exact-bed review, staff/manager authority, stale mappings and competing reservations. `AllocationWorkflowTests.test_proposal_drawer_uses_canonical_approval_and_signed_snapshot` covers the enhanced review path. Contention asserts a single assignment for a contested bed. |
| Arrival and departure | Reservation, standard and early check-in, zero and inherited grace, inclusive last campus-local day, no-show, cancellation and checkout. `HousingLifecycleTests.test_deadline_command_uses_inclusive_campus_grace_and_is_repeatable` checks the stored expiration transition. The cancellation test checks that only the intended bed is released. |
| Transfers and history | Direct transfers, coordinated cross-campus moves, 30-person bulk reservation, roommate consent and exact group destinations, cancellation, partial physical completion and history. Tests assert rollback of later reservation failures, independent physical completion, source/destination state and placement history, stale review and competing destination behavior. |

Chrome created two rooms through the floor generation dialog. PostgreSQL showed 7 rooms and 14 beds before the action, then 9 rooms and 18 beds after it. The zero-room submission reopened the form with a field-level error. An organizer received 404 on the invitee's response route. One fictional group request invalidated safely after an intervening reservation on a selected bed, leaving zero holds and zero booking reservations. A second request reached unanimous consent and moved from zero to two holds without creating a reservation. The manager reviewed the schedule and approved through the native browser form. Database reads confirmed both holds closed and both reservations matched the consented beds. Both assignments remained reserved.

## D10.3 authorization and isolation

The request suite exercised administrators, building managers, building staff, students and accounts without access. Accommodation tests check canonical-object and drawer scope, parent scope and submitted parent fields. Booking tests check queue scope, record and ticket access, CSRF and altered date/room/bed fields. Allocation tests check roster scope, view-versus-finalize authority and signed snapshots. Transfer tests check mixed-scope rosters, wrong participant consent, same-building boundaries and cross-campus placement authorization. Provisioning and roster import test modules cover administrator-only writes, protected previews and delivery.

The relevant DB assertions cover no mutation on denied operations, no partial commitment on rollback, exact-bed uniqueness under contention, valid state transitions and preservation of historical assignments. D10 changes to presentation and documentation do not alter locking, transaction boundaries or domain policy.

## D10.4 frontend and D10.5 accessibility

Chrome checked 21 representative pages at 1440, 1280, 1024, 768, 390 and 320 CSS pixels. All 126 recorded page-and-width combinations returned HTTP 200 with one main heading, no page-level horizontal overflow and no uncaught script exceptions. The pages included public sign-in and claim, administrator dashboard, university and accommodation pages, an empty campus, floor Map and Table, directories and profiles, student booking and invitation, manager queue and booking-period form, allocation, reservation, bulk transfer and import configuration.

- Visually reviewed the neutral shell and contextual detail hierarchy on a populated floor, the 390px navigation view and room-generation feedback. The Chinese fixture name rendered in the English workspace. The floor and booking-period samples exposed campus timezone offsets. Full browser localization remained unavailable.
- Tab reached the skip link and the mobile navigation button. The offcanvas opened with Space, kept Tab inside and returned focus on Escape. Enter opened a Bed drawer with focus inside. Escape returned focus and the canonical Bed route worked with scripting disabled.
- The floor generation dialog opened at 390px, showed its live configuration estimate, validated a zero count, returned focus after dismissal and reached a native fallback form. The successful submission returned to the same floor Table workspace. Native login, floor Table, booking, allocation and import entry pages rendered usable links or forms. The browser also received a login redirect with the original destination after removal of the session cookie.
- The booking-period calendar opened by keyboard, exposed a named dialog and its controlled popup, focused a control inside and returned focus on Escape. Invalid login rendered the generic error. Focus on that summary was inconclusive in the current automated replay. P13.2 previously verified it interactively.
- Axe-core reported zero violations across the scanned page states. Initial manual-review flags surfaced accessible names on generic language and dashboard elements. The fix gives those elements group semantics. The dashboard replay was clear at desktop and 320px. The calendar's closed popup control-reference flags remained incomplete in axe. The keyboard replay resolved the referenced dialog and verified its role, label, expanded state and focus while open. Wider manual contrast, actual browser zoom and reduced-motion coverage remain open.
- Bootstrap and icon assets in the automated harness came from the existing pinned-version local mirror through browser interception. That confirms rendering with those assets. Direct delivery on the release network remains a separate gate.

The implementation commit restores a visible 2px keyboard focus outline for workspace icon buttons and exposes programmatic group names for language availability and the dashboard bed metrics. A real Tab replay observed the green outline after the correction. The changes leave the approved layout and inventory operations intact.

Evidence is in `C:/Users/abrah/Documents/Codex/2026-12-17/new-chat/outputs/`. Representative files are `browser/floor-table-1440.png`, `browser/room-320.png`, `browser-replay/bed-drawer-390.png`, `browser-replay/generate-rooms-invalid-390.png`, `browser-replay/generate-rooms-success-390.png`, `browser-verified/keyboard-navigation-390.png`, `browser-verified/booking-period-calendar-390.png`, `browser-verified/login-error-390.png` and `browser-group/group-invitation-before-390.png`. The exact review and resulting reservation screen are in `browser-group/group-approval-exact-review-390.png` and `browser-group/group-exact-reservations-390.png`. The browser measurements and axe records are in `browser-evidence.json`.

The prior D9.5 fresh-profile replay found no server-rendered credential values after logout. The existing session and claim tests exercise proof/session invalidation. Saved-password autofill still needs a browser profile with saved fictional credentials and the owner's supported Chrome configuration. The historical account-activation report remains closed to investigation unless new evidence appears. [UAT-S1 disposition](UAT_S1_ACCOUNT_ACTIVATION_ACCEPTANCE.md)

The Chrome accessibility tree and axe results are automated evidence. Windows Narrator opened on the test desktop. The session rejected system audio capture because the active model lacks audio input. The sign-in accessibility tree was available, but spoken output could not be observed. Actual screen-reader verification remains open.

## D10.6 regression and release recommendation

| Check | Result |
| --- | --- |
| Focused workspace, navigation, dashboard and floor-generation suite | 40 passed in 27.626 seconds |
| Full PostgreSQL run started at the initial checkpoint | 1,496 passed in 1,010.783 seconds |
| Fresh full PostgreSQL run on the corrected checkout | 1,496 passed in 488.256 seconds with two workers |
| Django system check | No issues |
| Migration drift | No changes detected |
| JavaScript syntax | 16 scripts passed Node syntax checking |
| Git whitespace | Working diff and implementation commit passed |

Both PostgreSQL runs used disposable databases and test-only MD5 password hashing. The connection options reused the earlier diagnostic settings of `jit=off`, `enable_nestloop=off` and `statement_timeout=120000`. The earlier ordinary-planner symptoms remain tracked under P13.3. The regression does not establish production planner latency.

| Priority | Remaining work |
| --- | --- |
| Critical release blocker | Production acceptance remains gated on deployment, operations, rollback and disaster-recovery evidence. D10 covers the local product checkpoint. |
| High-priority defect or unresolved release verification | Complete actual screen-reader verification and confirm the pinned asset delivery path on the approved campus network. Earlier P13.2 verified a network failure for those assets. Continue the allocation planner investigation at P13.3. |
| Medium-priority improvement | Extend keyboard, actual browser and text zoom, high-contrast and touch coverage across validation, populated import previews, consent, approval and lifecycle flows. Reproduce saved-password autofill in a supported synthetic profile. |
| Low-priority refinement | Expand the copy and encoding review across less-used views and export surfaces. |
| Deferred enhancement | Reusable design guide. Full Chinese UI scope and notification availability remain outside the evidence for this release increment. |
| Owner policy | Decide the independent booking-period switch and the treatment of active requests and holds. The classified period requirement remains in force. |

Accept the D10 local stabilization changes and keep the production release gate open. The integrated database regression and sampled Chrome results support continuing the roadmap. The next implementation checkpoint is P13.3 performance, concurrency and database reliability. Carry open screen-reader, browser and asset-delivery verification through P13.2. P13.3 and later milestones were outside this execution.

[Production-readiness roadmap](PHASE_13_PRODUCTION_READINESS.md)
