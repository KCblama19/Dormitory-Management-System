# CampusDorm design requirements traceability

## Release operations

| Requirement | Implementation and evidence |
| --- | --- |
| Retain housing and institutional invariants during concurrent authority changes | [P13.3 concurrency prerequisite](P13_3_CONCURRENCY_PREREQUISITE.md) |
| Serve pinned frontend assets independently of the CDN | [P13.2-A self-hosted asset evidence](P13_2_A_SELF_HOSTED_ASSETS.md) |
| Execute confirmed imports outside browser requests, recover interrupted rows and preserve private artifacts | [P13.4 acceptance](P13_4_OPERATIONAL_RELIABILITY_ACCEPTANCE.md) and [reliability evaluation](research/CAMPUSDORM_OPERATIONAL_RELIABILITY_EVALUATION.md) |
| Apply established campus-local deadlines, share authentication limits, and provide private operational evidence | [P13.4 acceptance](P13_4_OPERATIONAL_RELIABILITY_ACCEPTANCE.md) and [operations runbook](OPERATIONS_RUNBOOK.md) |

The CampusDorm Design Spec summarizes the original owner feedback. This matrix traces that specification, the Product UI/UX Standard, the D0–D9 reports, and the D9.5 request. Historical browser evidence belongs to its named checkpoint. D9.5 evidence and its limits are recorded in the [residual design acceptance report](UAT_D9_5_RESIDUAL_DESIGN_ACCEPTANCE.md).

| Status | Meaning |
| --- | --- |
| Verified | Implemented and technically verified |
| Visual pending | Implemented, visual acceptance pending |
| Partial | Partially implemented or materially incomplete across the requested surfaces |
| Unverified | Not verified under the requested condition |
| Deferred | Deferred with explicit reason |
| Policy | Requires owner policy decision |

| ID | Owner requirement | Checkpoint and implementation | Status | Automated evidence | Browser or visual evidence | Owner acceptance / remaining work |
| --- | --- | --- | --- | --- | --- | --- |
| CD-001 | Rows open records and keep an explicit keyboard-accessible action | D2, `record-row.js`, `record-drawer.js`, directory templates | Visual pending | D2 directory regression | D2 row, explicit action and Escape replay | Integrated review pending |
| CD-002 | Create campuses and buildings with parent context and a next action | D3, accommodation hierarchy forms and detail templates | Visual pending | D3 hierarchy tests | D3 campus-to-building and setup replay | Integrated review pending |
| CD-003 | Admin building/floor filters, with staff restricted to assigned building | D2–D3, `DirectoryView.inventory_filters` | Verified | Hierarchy scoped filter tests | D2 staff scope and filter replay | Integrated review pending |
| CD-004 | Map and table share inventory and preserve building, floor, room and applicable filters | D3 and D9.5, `floor_inventory`, directory links | Visual pending | Filter parity and direct room-context tests | D9.5 admin Room and scoped Bed links plus Map and Table at all six widths | Integrated review pending |
| CD-005 | Compact CampusDorm calendar with direct month/year, date bounds, selection and keyboard interaction | D9.5, `date-picker.js`, `date-picker.css` | Visual pending | JS syntax and domain schedule regression | See D9.5 calendar replay | Screen reader, additional browser engines and owner review pending |
| CD-006 | Direct entry for date of birth and historical dates | D1 and D9.5, claim birthdate widget and native segmented input | Visual pending | Claim and DOB validation | D1 native max and D9.5 shared calendar evidence | Mobile assistive-technology replay pending |
| CD-007 | Preserve campus-local clock time and show the UTC offset for timestamps | D6 and D9.5, booking period and arrival forms | Verified | Period timezone/window and arrival tests | D6 period coverage and D9.5 period form replay | Additional arrival contexts pending in integrated review |
| CD-008 | Align profile tabs, related fields and scoped profile actions | D4, student/staff profile templates | Visual pending | D4 profile and scope regression | D4 at desktop, tablet and phone widths | Integrated review pending |
| CD-009 | Surface appropriate placement actions with campus/building context | D4 and A5, profile placement sections | Visual pending | Placement and scope regression | D4 protected profiles and role-appropriate actions | Integrated review pending |
| CD-010 | Keep allocation roster, methods and exact review easy to follow | D5 and D9.1, allocation workspace and shared stepper | Visual pending | Allocation roster, review and contention tests | D5 all methods, drawer and native mapping | Integrated review pending |
| CD-011 | Filter eligible booking rooms automatically and expose clear filters when active | D2, D6 and D9.5, booking room-search form and queue filters | Visual pending | Booking discovery and scoped queue tests | D9.5 calendar selection refreshed eligible rooms and Clear filters restored the initial search | Group and optional building filter combinations remain for integrated UAT |
| CD-012 | Show bed labels, explicit selection, and understandable unavailable states in solo and group booking | D6 and D9.5, exact bed picker and shared components | Visual pending | Exact mapping and conflict tests | D6 list/map and selection | Review unavailable cursor and labels in integrated UAT |
| CD-013 | Provide explicit invitation response, Accept and Decline, with the decline consequence | D6, booking invitation | Visual pending | Invitation scope, expiry and consent tests | D6 invitation response | Integrated review pending |
| CD-014 | Use meaningful solo/group columns and row/view actions in booking lists | D2 and D6, booking list and queue | Visual pending | Booking queue and scope tests | D2 booking drawer and D6 role paths | Integrated review pending |
| CD-015 | Approve/reject inside the drawer and return to the filtered queue | D6, booking drawer and decision forms | Visual pending | Stale approval, rejection and return URL scope tests | D6 inline approval and filtered queue | Integrated review pending |
| CD-016 | Present booking period schedule, campus time and schedule-derived status | D6 and D9.5, period list and form | Verified | Booking period boundaries and classification tests | D6 schedule and D9.5 period form | Integrated review pending |
| CD-017 | Independent booking-period on/off control | D9.5 policy disposition | Policy | Existing schedule behavior covered | Upcoming, Open and Closed remain schedule-derived | Owner must decide the effect on existing requests and holds |
| CD-018 | Render readable, semantic status pills and use real state labels | D1, D3, D6 and D9.5, shared status CSS and booking hold labels | Visual pending | Inventory state and booking tests | D3 all inventory states and D9.5 booking detail | Cross-role contrast and consistency review pending |
| CD-019 | Actionable dashboard counts lead to matching scoped filters | D2 and D4, dashboard selectors and templates | Visual pending | D2 dashboard scope and filters | D4 dashboard directory links and D9.5 student/staff dashboard widths | Replay representative count-to-result comparisons across all roles |
| CD-020 | Present current decision facts first, with drawer actions, native routes and focus return | D2, D6, D7, record drawer and decision partials | Visual pending | Drawer, validation and policy tests | D2/D6/D7 keyboard and drawer coverage | Screen-reader and all edge-state replay pending |
| CD-021 | Surface transfer actions, dates, destination, consent and physical completion | D7 and D9.2–D9.4, assignment and transfer workspaces | Visual pending | Direct, bulk and group transfer tests | D7 and D9 transfer evidence | Integrated review pending |
| CD-022 | Make checkout explicit and preserve placement and occupancy history | D7, lifecycle forms and services | Visual pending | Checkout and termination tests | D7 checkout approval | Integrated review pending |
| CD-023 | Honor campus grace periods, including a zero override and final campus-local day | D9.1, campus policy and reservation schedules | Verified | Campus defaults, stale review and inclusive deadline tests | D9.1 evidence | Integrated review pending |
| CD-024 | Fit forms, actions, meaningful tables and long values into actual content widths | D1–D9.5, shared components and targeted booking hold adjustment | Partial | Existing rendering regressions | D0–D9 role samples plus D9.5 targeted widths | Less-used pages, zoom and all role/long-value combinations still need integrated review |
| CD-025 | Use readable housing language and concise location labels | D1–D7 and D9.5, hold and allocation copy | Partial | Booking rendering and scope tests | D9.5 hold history sample | System-wide copy review remains open |
| CD-026 | Correct malformed text and retain valid Unicode | D1 and D9.5 source review | Partial | Existing booking encoding regression and import parsing coverage | Historical multilingual hierarchy fixtures | D9.5 PDF and full imported multilingual rendering replay pending |
| CD-027 | Diagnose login and claim autofill after logout and identity switching | UAT-S1 and D9.5, login and claim forms | Unverified | Claim security regression covers session and proof invalidation | Fresh profile evidence in D9.5 report | Saved-password reproduction on owner-supported Chrome configuration pending |
| CD-028 | Use the claim progress component for booking, allocation, import and bulk/group transfers | D9.1–D9.4, shared workflow progress template | Visual pending | D9 workflow rendering tests | D9 width replay, D9.5 targeted baseline captures | Long/conditional labels and integrated owner review pending |
| CD-029 | Provide native disclosures with compact right-aligned chevrons | D9.5, shared disclosure styles and information templates | Visual pending | Django template regression | D9.5 booking history replay | Review every disclosure type and screen-reader behavior |
| CD-030 | Keep import mapping understandable and hide advanced options until needed | D8 and D9.5, import mapping, recognized matches and configuration | Visual pending | D8 import validation and reference matching suite | D8 import and D9.5 configuration baseline | Integrated review pending |
| CD-031 | Deliver a reusable, project-independent frontend design guide | P13.6 | Delivered | Documentation review | D0–D10 design evidence | [Product frontend design standard](PRODUCT_FRONTEND_DESIGN_STANDARD.md) |
| CD-032 | Keep canonical accommodation details child-first with a compact summary, configuration and glance panel | D9.6, contextual detail workspace and compact Bed | Verified | Canonical detail, empty state and summary regression | Authenticated Chrome desktop and responsive captures in D9.6 report | Owner visually approved D9.6. Screen-reader verification remains open |
| CD-033 | Keep contextual inventory and related records within actor and parent scope | D9.6, scoped inventory, assignments, history and allocations | Verified by regression | Same-name scope isolation, bounded table queries, denied action and identity protection tests | Related sections and floor Map/Table evidence in D9.6 report | See D9.6 report for browser verification limits |
| CD-034 | Distinguish physical capacity, effective configuration and bed commitments in canonical details | D9.6, physical capacity and state presentation | Verified by regression | Retired position, zero denominator, maintenance, restriction, inheritance and commitment tests | Bed state and restriction examples in D9.6 report | Owner review pending |
| CD-035 | Select an authorized campus and building in student and staff forms and the allocation workspace | D11.1 | Implemented | Campus and scope validation, review invalidation and roster regression | Authenticated Chrome and native-path results in the acceptance report | [D11.1 evidence](UAT_D11_1_DEPENDENT_SELECTION_ACCEPTANCE.md) |
| CD-036 | Explain administrative allocation eligibility and let global administrators establish missing institutional authorization in context | D11.2 | Implemented | Effective dates, commitment conflicts, scoped and forged requests, concurrent confirmations and roster revalidation | See acceptance report | [D11.2 evidence](UAT_D11_2_ALLOCATION_PLACEMENT_ALIGNMENT_ACCEPTANCE.md) |
| CD-037 | Surface role-scoped in-app notifications, unread state and contextual workflow links | D11.3 | Implemented | Transaction rollback, repeat processing, CSRF, scope revocation, pagination and bounded preview tests | See acceptance report | [D11.3 evidence](UAT_D11_3_NOTIFICATIONS_ACCEPTANCE.md) |
| CD-038 | Search and review read-only administrative audit records with historical actor authority | D11.4 | Implemented for covered events | Authorization, rollback, historical snapshots, filters and pagination | See acceptance report | [D11.4 evidence](UAT_D11_4_AUDIT_LOGS_ACCEPTANCE.md) |
| CD-039 | Review operational housing and import reports with authorized filters and export matching results | D11.5 | Implemented | Inventory, workflows, scope, calendar boundaries, pagination and CSV coverage | See acceptance report | [D11.5 evidence](UAT_D11_5_REPORTS_AND_EXPORTS_ACCEPTANCE.md) |
| CD-040 | Review and complete authorized arrivals and departures, individually or by explicitly selected batch | D11.6 | Implemented | Scope, campus dates, exact mappings, transfer boundary, contention and atomic rollback | See acceptance report | [D11.6 evidence](UAT_D11_6_RECEPTION_AND_RESERVATION_SLIPS_ACCEPTANCE.md) |
| CD-041 | Print scoped individual reservation slips from finalized housing assignments | D11.6 | Implemented | Individual ownership, scope, lifecycle status and isolation between printed slips | See acceptance report | [D11.6 evidence](UAT_D11_6_RECEPTION_AND_RESERVATION_SLIPS_ACCEPTANCE.md) |
| CD-042 | Browse the current compatible designated building before choosing an arrival date | D11.7 | Implemented | Current and dated authorization, inventory state, future and closed periods, scoped links and bounded directory reads | See acceptance report | [D11.7 evidence](UAT_D11_7_STUDENT_ACCOMMODATION_EXPERIENCE_ACCEPTANCE.md) |
| CD-043 | Present the student's booking, arrival, current accommodation and historical outcomes in context | D11.7 | Implemented | Booking consent and terminal outcomes, assignment lifecycle, own-slip access and notification scope | See acceptance report | [D11.7 evidence](UAT_D11_7_STUDENT_ACCOMMODATION_EXPERIENCE_ACCEPTANCE.md) |

## D10 functional reconciliation

The classifications below apply to the current product requirements and the completed checks documented in the [integrated acceptance report](UAT_D10_INTEGRATED_PRODUCT_ACCEPTANCE.md). Individual D1–D9.6 rows above retain their checkpoint-specific evidence.

| Requirement | D10 disposition | Evidence and remaining acceptance |
| --- | --- | --- |
| Hierarchy, inherited configuration, generation and reconfiguration, conditions, capacity and occupancy | Implemented and verified | Accommodation hierarchy and inventory regression, scoped detail and Map/Table visits. |
| Canonical child-first details and scoped related records | Implemented and verified | CD-032 through CD-034, D9.6 owner visual approval and D10 representative pages. Assistive-technology acceptance remains a separate requirement. |
| Individual and bulk provisioning, campus-scoped reference matching and import confirmation | Implemented and verified | Profile provisioning, placement, import and references suites. Browser audit covers configured representative surfaces. |
| Claim, authentication, password replacement and invalidation | Implemented and verified | Accounts and profile claim regressions and redirect replay. Saved-password behavior has its own requirement below. |
| Campus and building authorization, independent of enrollment | Implemented and verified | A5 tests and the fresh provisioning-to-checkout workflow. New booking periods retain classification. |
| Exact solo/group booking, consent, periods, holds and decisions | Implemented and verified | Booking queue, signed reviews, cross-scope and contention regressions. |
| Automatic, Recommended and Manual administrative allocation | Implemented and verified | Exact mappings, role checks, stale review, rollback and concurrency regressions. |
| Check-in, campus grace, expiration, cancellation and checkout | Implemented and verified | Campus-local bounds, physical state and commitment history assertions. |
| Individual, batch and roommate transfers | Implemented and verified | Exact destination, scope, consent, atomic reservation, cancellation and physical completion regressions. |
| End-to-end frontend workflows, responsive layouts and native paths | Implemented but not fully verified | Representative six-width and no-script evidence. Remaining interactive state, touch and alternative-engine coverage is in D10. |
| System-wide density, terminology and encoding (CD-024–026) | Partially implemented | Representative narrow and bilingual fixture coverage. The full copy, long-value and export audit remains open. |
| Screen-reader operation, browser zoom and saved-password autofill (CD-027) | Implemented but not fully verified | Automated accessibility and session evidence. Manual assistive-technology and saved-profile browser assessment remain open. |
| Full Chinese interface | Deferred by explicit owner decision (D11.8) | English interface and Unicode data presentation remain. The unfinished language indicator is removed from the authenticated shell in D11.9. |
| Independent booking-period switch (CD-017) | Requires owner policy decision | Define what happens to active requests and holds. |
| Project-independent frontend guide (CD-031) | Deferred at D10, delivered at P13.6 | [Product frontend design standard](PRODUCT_FRONTEND_DESIGN_STANDARD.md) |
| Ordinary-planner allocation performance | Verified on synthetic PostgreSQL fixtures | P13.3 rewrote the advisory roster predicate. Measured first-page, last-page and exact-ID reads, added a query-growth test and ran all 1,497 tests with ordinary planner settings. [P13.3 acceptance](P13_3_PERFORMANCE_ACCEPTANCE.md) |
| Supervised deployment and isolated recovery | Deployment package prepared. Host acceptance tracked separately. | P13.5 deployment, archive integrity, isolated restore, post-restore workflows and failure evidence. Proposed recovery objectives require owner approval. [P13.5 acceptance](P13_5_DEPLOYMENT_RECOVERY_ACCEPTANCE.md) |

## P13.6 release reconciliation

The [final acceptance report](P13_6_FINAL_ACCEPTANCE.md) maps the implementation, D0–D10 and Phase 13 checkpoints to current evidence. The [release decision](RELEASE_READINESS_DECISION.md) retains the historical incident disposition, independent booking-period policy, directory performance follow-up, screen-reader and saved-password gaps and host-specific gates. The self-hosted asset path supersedes the external CDN limitation recorded in D10.

| Original requirement or proposal | Final disposition |
| --- | --- |
| Automatic housing release on campus change | Superseded by the approved physical lifecycle and history-preservation rules. [Architecture alignment](A5_ACCOMMODATION_FIRST_ARCHITECTURE.md) |
| Optional delegate role | Outside current scope. The accepted roles are global administrator, building manager, building staff and student. |
| Generalized event notifications | Delivered at D11.3 for supported operational events and authorized recipients. [D11.3 acceptance](UAT_D11_3_NOTIFICATIONS_ACCEPTANCE.md) |
| Administrative audit trail | D11.4 centralizes documented business events and provides safe access to Django admin history. The acceptance report records domain evidence and remaining gaps. [D11.4 acceptance](UAT_D11_4_AUDIT_LOGS_ACCEPTANCE.md) |

## D11.9 refinement reconciliation

The binding D11.9 visual reference guides the CampusDorm shell, dashboard hierarchy, compact bed positions and operational presentation. The existing role and institutional scope remain authoritative. See [D11.9 acceptance evidence](UAT_D11_9_FINAL_VISUAL_AND_INTEGRATED_ACCEPTANCE.md) for actual verification and outstanding owner acceptance.

| Requirement | Disposition |
| --- | --- |
| Shared shell, dashboards, compact position tiles, reception and monitoring presentation | Implemented and verified in representative browser captures at six viewport widths. Outstanding owner visual and assistive-technology acceptance is recorded in D11.9. |
| Global administrator accommodation control centre | D11.9-R restores the owner's preferred five primary metrics, secondary bed states, selected-floor inventory, pending decisions, reception, campus and booking charts, building utilisation and recent audit activity. Verification and owner visual approval are tracked in the [D11.9-R report](UAT_D11_9_R_ADMIN_DASHBOARD_ACCEPTANCE.md). |
| Floor generation limits and simulation | Revised to the bounded building-setup room and bed limits; focused PostgreSQL verification recorded in D11.9. |
| Unexpected skip-link appearance | Not reproduced on initial load, keyboard activation, browser Back and representative focus-return replay. Native accessible link retained. |
| English and Simplified Chinese localization | Deferred by explicit owner decision. Existing internationalization infrastructure retained. |
| Independent booking-period enable/disable | Requires owner business-policy decision. |
| Deployment and disaster recovery | Prior local isolated evidence remains applicable to its checkpoint. Host-specific deployment, recovery and final release acceptance remain gated. |
