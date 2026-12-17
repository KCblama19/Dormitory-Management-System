# UAT-D11.4 audit logs and administrative accountability

Baseline branch `feature/production-readiness`, checkpoint `2dd26fe3fea990f99bda42b79b7524ff1919d74a` (UAT-D11.3). The reference screenshots were unavailable in the attachment and local audit references. The directory and centered detail dialog follow the written requirements and CampusDorm workspace styles.

## Starting point

CampusDorm used Django admin's `LogEntry` for its model-admin history and academic-reference changes. It stored the actor's account ID, target content type and key, action time, action flag, object representation and optional change message. A linked account exposed its current information, and these rows had no historical role or accommodation scope. Legacy admin records containing object descriptions or handwritten change messages could carry personal information. The new directory reads only the legacy structural fields and omits the original object representation and change message from the query. No production history was scanned for sensitive values.

Booking and allocation decisions, housing lifecycle operations, reviewed academic histories and bulk imports already retained action-specific evidence in their domain tables. Notification records represented recipient delivery and read state, operational telemetry represented worker and security outcomes, and neither provided a searchable accountability history. There was no CampusDorm audit directory or domain audit policy granting audit access to building-level roles.

## Event coverage

| Workflow | Existing evidence | D11.4 audit records and boundary |
| --- | --- | --- |
| Account identity and access | User state, claim state, existing restriction and credential workflow | Student and staff provisioning, claim activation, student account lock/suspension/restoration, staff account state, credential reissue, staff role and building responsibility. Authentication failures remain in the existing security path. Credentials and credential delivery contents are excluded. |
| Institutional and academic configuration | Academic reference and review records; institution and catalog rows | University/campus creation, updates and availability, academic catalog changes, academic-year lifecycle, academic-reference changes and corrections to historical record relationships. Individual enrollment lifecycle transitions remain available in their existing domain history. |
| Students and staff | Profile rows and campus/building placement history | Profile creation and supported profile updates, admission decisions, eligibility changes, campus assignment/transfer/end/arrival and building authority grant/end. The audit history omits personal profile field values. |
| Imports | Reviewed batch plans, row outcomes and private worker telemetry | Profile import confirmation and terminal completion with counts and the original confirmer's ID. Completion is attributed to the system. Academic catalog imports retain their created record events. Per-row validation, preview, credential deliveries and temporary worker interruptions use existing records and telemetry. |
| Inventory | Physical inventory and configured availability | Building, floor, room and individual bed creation, missing-bed generation, room batches, building setup batches, room reconfiguration, availability and supported floor restrictions. Setup events include counts and group generated beds by room. |
| Booking | Booking, participant and hold states and decisions | Solo/group submission, participant response, direct and legacy approval, rejection, withdrawal/cancellation, expiry, invalidation and booking-period changes. Hold changes are part of the corresponding booking action. |
| Administrative allocation | Review proposal and final member-to-bed outcomes | Proposal creation, finalization with reservation count, and rejection or withdrawal of open members. The allocation reference leads an operator to the domain record through existing authorized workflows. Intermediate bed selection and refresh actions do not create separate audit records. |
| Assignment lifecycle | Assignment and linked request state, reviewer and timestamps | Check-in, reservation cancellation and scheduled expiry, checkout and extension request/decision, eligibility review and termination. Reminder delivery and overdue reminders remain notification events. |
| Transfers | Transfer, reservation, group consent and batch records | Individual request, approval, rejection, cancellation request, cancellation, completed move and destination reservation expiry; batch submission and decision; group submission and consent. A batch or transfer reference represents the related decision and housing changes. |
| System configuration and background work | Deployment configuration, process logs, security budgets and audited domain outcomes | Domain configuration changes and background committed outcomes listed above. Environment changes, unsuccessful authentication and worker errors stay in private operations tooling. No new system configuration or export workflow. |

## Semantics, authorization and retention

- The existing domain services write to `core_auditrecord` within their enclosing database transaction. Audit write failure rolls back the mutation. A failed or stale mutation emits no success row. Repeated lifecycle tasks use existing locks and terminal-state checks. A profile import worker emits its terminal record when the batch closes. Its initiating administrator is evidence on the record and the actor is System.
- Each entry has an event key, independent row and resource references, captured account ID and username, actor role at the operation, and a recorded timestamp. Scope is captured from the affected entity on the write path where available. Cross-building operations can have one principal scope plus a related ID or batch reference. The directory filters the captured identifiers and never infers historical scope from present assignments.
- Only active global administrators can use either directory history or detail route. Role filters describe the historical actor. Pagination, match counts, legacy history and detail requests use the same access gate. Django admin privileges alone confer no audit access. Related resource keys remain text in the directory and details. Opening a live record uses its existing authorized workspace workflow.
- Usernames are account identifiers. The writer has a typed allowlist for context and prior/new values, and the selector reapplies the allowlist at render time. Fields can include known role/status values, references, counts, dates, and Boolean outcomes. Free-text reasons can contain credentials or personal details, so supported events record the presence of a reason and keep its prose in the original workflow. The UI escapes values and does not display raw JSON, arbitrary record representations, uploaded content or exceptions.
- CampusDorm exposes GET/HEAD read paths and does not register the new table in Django admin. Model and normal queryset mutation methods reject changes. There is no database append-only trigger or cryptographic guarantee. Privileged database operators and raw maintenance paths retain existing capabilities. Existing Django admin actor relationships are unchanged and depend on their legacy foreign keys. The schema migration adds the audit table without backfilling or rewriting history.
- Audit records are part of the database backup and restore process. Backups include the new table and its indexes when captured after migration. Audit retention remains an institutional policy decision documented in the operations runbook. This checkpoint introduces no cleanup job or retention deadline.

## Directory and detail

Monitoring in the workspace sidebar links to the directory. The directory queries 25 rows per page, ordered by recorded timestamp and descending record ID. It supports search by account ID or username, event identifier, resource type and record reference, plus category, historical role, date, campus and building filters. Django admin history is selectable in the same directory and never claims a known original authority where one was unavailable. Detail links carry the directory query string back to the previous page. The Bootstrap modal uses the authorized detail page, gives keyboard focus to Close, supports Escape and restores focus to the originating link. The audit detail page works via the native link with JavaScript disabled.

## Performance

Disposable PostgreSQL 18.6 exercised 50,029 audit rows, of which 29 were generated by UniversityService and 50,000 were synthetic. The selector uses one count and one query for up to 25 projected rows on an ordinary matching page. A detail uses one audit query. The normal workspace shell performs its existing authentication and navigation queries separately. No per-row joins are required for domain history. Measured page-select examples were approximately 0.15 ms for recent records (chronology index), 0.13 ms for an institution category with 29 matches (event index and small sort), 0.21 ms for the building filter with 10,000 matches (scope index and incremental sort), and 0.15 ms for an actor substring when matching rows were recent. These are local execution-plan observations, with default planner settings, excluding the count query and HTTP time. Unselective substrings, exact counts and high page offsets can still scan a substantial portion of the audit history. Query plans are included with the verification artifacts.

## Verification

Nine focused PostgreSQL tests passed in 13.595 seconds. They cover committed actions, rollback and validation, historical identity and a manager's former role, redacted historical rendering, GET-only authorization, stable ordering, bounded queries, and concurrent inventory generation. Django system checks, migration drift checks and JavaScript syntax checks for all 17 project scripts passed.

Authenticated headless Chrome ran against a separate disposable PostgreSQL database, using fictional accounts and 29 real university creation operations. Session cookies were seeded through Django's test client for the browser replay.

| Account and viewport | Observed behavior | Capture |
| --- | --- | --- |
| Global administrator, 1440 × 900 | Verified 25 rows on the first page, searched for the acting account, and opened the second results page with the search retained. | `d114-admin-desktop.png` |
| Global administrator, 850 × 900 | Used Enter to open the record, confirmed focus on Close, and used Escape to return focus to the originating link. | `d114-admin-tablet-modal.png` |
| Global administrator, 390 × 900 | Verified a bounded page width, active role and event-category filters, server-rendered detail with JavaScript disabled, and a return link carrying the page number. | `d114-admin-mobile.png`, `d114-admin-mobile-detail.png` |
| Building manager, building staff, student | The filtered directory and direct detail both returned 403 when opened with each authenticated role. | Browser replay output |

All 1,528 PostgreSQL regression tests passed in 329.121 seconds, including the existing migration rollback coverage. The fresh disposable PostgreSQL 18.6 cluster used three test workers, ordinary planner settings, test-only MD5 hashing, and fsync disabled. The configured application database was untouched. Git whitespace checks passed.

## Remaining boundaries

- Legacy admin records retain their original structure. Historical roles, scope and before/after values are shown only where captured. Placement scope filters use stored identifiers and can miss the other side of a cross-building operation.
- The coverage matrix lists the supported workflow events. Individual enrollment transitions, proposal revisions, raw infrastructure and command telemetry remain in their existing domain or operational history. Audit exports, read access for scoped staff, and a retention schedule require separate product decisions.
- The local Chrome replay covers the demonstrated paths. Production browser matrices, institutional retention and role-grant configuration remain outside this checkpoint.
