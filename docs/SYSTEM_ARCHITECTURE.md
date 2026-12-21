# System architecture

The application described here corresponds to main revision `6a70e64589736bb3581f253b787dce9b676ac562` (feature implementation `01c16af88a3382940ed84e48e3c50f42d23407fd`).

## Module boundaries

| Module | Responsibilities and implementation |
| --- | --- |
| [Accounts](../apps/accounts/) | Authentication, active accounts, claiming, dashboards. User stores authentication identity and account type. |
| [Profiles](../apps/profiles/) | Student and staff institutional IDs, admission, academic references, enrollment, dated campus/building placement, provisioning and bulk imports. |
| [University](../apps/university/) and [Accommodation](../apps/accommodations/) | Institutional and physical hierarchy, inventory configuration and compatibility. |
| [Bookings](../apps/bookings/) | Booking periods, requests, participants, consent, exact holds, roommate groups and approval. |
| [Assignments](../apps/assignments/) | Administrative allocation requests/members, reservations, physical occupancy, checkout, extensions and transfer requests/batches. |
| [Core](../apps/core/) | Shared authorization policies, lock helpers, audit and operational commands. |
| [Notifications](../apps/notifications/) and [Reports](../apps/reports/) | Persisted event notices and scope-filtered operational reporting/export. |

Views orchestrate HTML form submissions and GET reads. Forms validate input, selectors assemble scoped reads, and business services coordinate validated state changes. Policies distinguish domain authority from Django's administrative flag. The same form and service validation applies when a scripted UI enhancement is unavailable.

~~~mermaid
flowchart LR
    Browser --> Views[Django views and forms]
    Views --> Policies[Authorization policies]
    Views --> Selectors[Scoped selectors]
    Views --> Services[Transactional services]
    Services --> Policies
    Services --> ORM[Django ORM and constraints]
    Selectors --> ORM
    ORM --> DB[(PostgreSQL)]
    Views --> Templates[Django templates and Bootstrap]
    Templates --> Browser
    Worker[Import worker and maintenance commands] --> Services
~~~

Keeping the application in a modular monolith allows inventory, eligibility, consent, reservations and audit changes to participate in a single database transaction. PostgreSQL supplies the durable import queue, row outcomes and shared authentication counters. A separate broker would introduce delivery coordination across the same business commits. This design requires database connectivity for writes and shared authentication state. It also places request, preview and query workloads on the database, making measured query behavior and worker supervision important. See [performance evaluation](research/CAMPUSDORM_PERFORMANCE_EVALUATION.md) and [operational reliability](research/CAMPUSDORM_OPERATIONAL_RELIABILITY_EVALUATION.md).

## Institution and data model

~~~mermaid
erDiagram
    UNIVERSITY ||--o{ CAMPUS : contains
    CAMPUS ||--o{ BUILDING : contains
    BUILDING ||--o{ FLOOR : contains
    FLOOR ||--o{ ROOM : contains
    ROOM ||--o{ BED : contains
    BED_CONFIGURATION ||--o{ BUILDING : default_for
    BED_CONFIGURATION o|--o{ ROOM : override_for
    USER ||--o| STUDENT : identity
    USER ||--o| STAFF : identity
    BUILDING ||--o{ STAFF : scope
    STUDENT ||--o{ ENROLLMENT : history
    STUDENT ||--o{ CAMPUS_PLACEMENT : history
    CAMPUS ||--o{ CAMPUS_PLACEMENT : authorization
    CAMPUS_PLACEMENT ||--o{ BUILDING_PLACEMENT : contains
    BUILDING ||--o{ BUILDING_PLACEMENT : authorization
    STUDENT ||--o{ BOOKING_PARTICIPANT : consents
    BOOKING_REQUEST ||--o{ BOOKING_PARTICIPANT : roster
    BOOKING_REQUEST o|--o| ALLOCATION_REQUEST : provenance
    BED o|--o{ BOOKING_PARTICIPANT : selection
    BOOKING_PARTICIPANT ||--o{ BOOKING_HOLD : hold_history
    BED ||--o{ BOOKING_HOLD : claims
    STUDENT ||--o{ ALLOCATION_MEMBER : decision
    ALLOCATION_REQUEST ||--o{ ALLOCATION_MEMBER : roster
    ALLOCATION_MEMBER o|--o| ASSIGNMENT : origin
    STUDENT ||--o{ ASSIGNMENT : history
    BED ||--o{ ASSIGNMENT : commitment
    ASSIGNMENT ||--o{ TRANSFER_REQUEST : source
    BED ||--o{ TRANSFER_REQUEST : destination
    TRANSFER_REQUEST o|--o| ASSIGNMENT : destination_reservation
~~~

The diagram emphasizes core foreign-key relationships rather than every optional relation or constraint. The [booking models](../apps/bookings/models/booking_models.py) record request, participant and hold lineage, and the [assignment models](../apps/assignments/models/) preserve assignment provenance through an allocation member or transfer request. Exact booking approval creates a completed booking-origin allocation request linked to the booking and one member per student in the same transaction. Roommate groups and membership records hold a roster distinct from a specific booking's recorded participants. Transfer batches and consent records coordinate multiple source assignments and exact destination beds. Enrollments and academic references record optional institutional study data, with dated progression and corrections preserved.

Academic references and enrollment are optional for housing. Campus and building placements are effective dated intervals, with end-exclusive boundaries. Academic years classify records and do not automatically terminate housing eligibility. Building authorization must be compatible with the effective campus and housing policies. It does not reserve a bed.

## Authority

The [policy package](../apps/core/policies/) applies current account status and institutional role. An institution provisions accounts and profiles. A student claims the account through the issued credentials and identity checks. The administrator controls admission, housing eligibility and placement independently.

| Role | Authorization boundary |
| --- | --- |
| Global administrator | System-wide identity, placement, inventory and authorized housing decisions. |
| Building manager | Current assigned building; approval of human-selected allocations, booking decisions, transfers and other scoped housing decisions. |
| Building staff | Current assigned building; authorized automatic allocation, preparation of reviewed proposals, inventory reads and day-to-day reception. |
| Student | Personal identity, eligible room discovery and own booking, consent and permitted housing lifecycle actions. |

Global administrators authorize campus and building placements. Managers and staff operate within their assigned building, with separate powers for execution and approval. Students act through their own identities and effective housing eligibility. The actor helper reloads current authority and can hold it through a protected transaction. Reports, audit and notification queries enforce audience or resource scope. Read permissions and write decisions are evaluated server-side.

## Booking and allocation

- Individual and group student booking requests carry explicit bed selections. Group participants consent before holds are acquired. A final authorized approval validates exact holds, creates reservations and consumes holds atomically. Booking periods are schedule-derived.
- Administrative allocation offers Automatic system-selected execution, Recommended suggestions and Manual exact mapping. Human-selected staff proposals require authorized manager/global administrator finalization. A final decision revalidates the reviewed mapping and current eligibility. All operational buildings support these methods.
- Roommate membership and consent are modeled separately from physical bed occupancy.

| Allocation method | Selection and trade-off |
| --- | --- |
| Automatic | The service selects eligible beds in the transaction. It reduces operator selection work and is constrained by current inventory and configured compatibility. |
| Recommended | A ranked compatible mapping is advisory until review and finalization; availability can change after the ranking. |
| Manual | An explicit operator mapping supports accommodation-specific decisions but requires validation of every selected student and bed. |

Allocation members preserve individual outcomes, including unresolved members and partial results where explicitly requested. A recommendation remains advisory until authorized finalization rechecks and commits the exact mapping or returns a conflict.

See [booking service](../apps/bookings/services/booking_service.py), [allocation service](../apps/assignments/services/allocation_service.py), [booking operations](BOOKING_OPERATIONS.md) and [assignment operations](ASSIGNMENT_OPERATIONS.md).

## Assignment lifecycle

~~~mermaid
stateDiagram-v2
    [*] --> Reserved: approved or allocated
    Reserved --> CheckedIn: confirmed arrival
    Reserved --> Cancelled: authorized cancellation
    Reserved --> Expired: grace deadline elapsed
    CheckedIn --> CheckedOut: confirmed departure or completed transfer
    CheckedIn --> Terminated: authorized physical departure
    CheckedOut --> [*]
    Cancelled --> [*]
    Expired --> [*]
    Terminated --> [*]
~~~

Booking approval, administrative allocation and transfer approval each create a reservation with its own provenance. An overdue reservation within grace remains reserved. Expected checkout is a planning date, and leaving residence requires a recorded physical event. A reservation commits a bed but remains distinct from checked-in occupancy. The arrival workflow, checkout, deadline extension, reservation cancellation and transfer operations retain dated history. Transfer approval can reserve a destination while the source remains occupied. Physical completion records the source transition and destination assignment. Direct, individual, bulk and consented group transfer paths use explicit mapping and revalidation. Changes in institutional eligibility or placement trigger review where applicable, preserving physical housing until an authorized lifecycle decision. In a coordinated transfer the administrator reviews the specific source, destination, placement interval and date. Approval reserves the destination. Completion atomically closes the source assignment, checks in the destination and, if authorized, closes and creates the applicable placement intervals. A cancellation or expiry of the destination preserves the occupied source.

~~~mermaid
flowchart LR
    Proposed[Pending transfer: source occupied] --> Approved[Approved: source occupied, destination reserved]
    Approved --> Completed[Completed: source checked out, destination checked in]
    Proposed --> Closed[Rejected or cancelled: source preserved]
    Approved --> Released[Cancelled or expired: destination released, source preserved]
~~~

See [allocation and assignment operations](ASSIGNMENT_OPERATIONS.md) for review and physical lifecycle procedures.

## Transactions and integrity

The assignment, booking and transfer services use Django atomic transaction boundaries, shared/exclusive PostgreSQL row locks and revalidation after lock acquisition. [Lock helpers](../apps/core/db/locking.py) require an enclosing transaction, and [actor locking](../apps/core/policies/actor.py) uses shared NOWAIT locks with conflict feedback when authority is being modified. [Identity coordination](../apps/core/db/identity_locks.py) uses transaction-scoped advisory locking. PostgreSQL enforces the following representative invariants:

| Invariant | Model source |
| --- | --- |
| Non-overlapping authoritative campus and building intervals | [Campus placement](../apps/profiles/student/models/campus_assignment.py), [building placement](../apps/profiles/student/models/building_placement.py) |
| At most one open hold per bed and participant, valid closure | [BookingHold](../apps/bookings/models/booking_models.py) |
| At most one reserved/checked-in assignment per bed and valid lifecycle/origin state | [Assignment](../apps/assignments/models/assignment.py) |
| Unique reviewed allocation members and transfer consent targets | [Allocation member](../apps/assignments/models/allocation_request_member.py), [Transfer batch](../apps/assignments/models/transfer_batch.py) |
| Recipient/event/key uniqueness for notifications | [Notification](../apps/notifications/models.py) |

Cross-table conflicts between holds and assignments also require service-level coordination. Conditional unique indexes protect each table, and workflow locks serialize commitment checks across them. The services also check overlapping student commitments, room capacity, bed condition, reviewed roster, placement and effective calendar dates.

### Lock ordering and transaction boundaries

Primary-key ordering reduces deadlock risk when a workflow locks multiple rows. Services follow resource-specific tiers, then re-read the relationships and decision state. Representative paths are:

- Allocation locks students exclusively in sorted primary-key order, then university, campus and building in shared mode. It subsequently locks floor/room inventory and candidate beds, checks commitments and creates assignments inside its transaction.
- Booking review first acquires exclusive locks on the recorded applicant and group participants in student primary-key order. It then acquires shared locks on the university, campus, building and floor, an exclusive room lock, exclusive held-bed locks in primary-key order, and finally an exclusive booking-request lock. Hold acquisition and release use the same room/bed serialization, including when a bed is already unavailable. Approval consumes the exact live holds and creates reservations as one atomic operation.
- A transfer batch locks all distinct affected students, then both source and destination hierarchy paths by resource tier and sorted primary key. Rooms are locked exclusively to protect occupancy and compatibility checks. Source assignment and workflow locks follow. The locked destination reservation and reviewed placement plan are rechecked at physical completion.
- Inventory configuration acquires parent locks ahead of exclusive room or changed resource locks. Shared parent locks allow independent room decisions to proceed while preventing conflicting hierarchy changes.
- Acting-user checks reload the account and current staff profile. The staff lifecycle and authority helper acquire profile before account. Shared NOWAIT authority locks prevent a concurrent revocation from committing between validation and a protected write, and return a retryable conflict when revocation already holds the row.
- Bulk identity coordination uses transaction-scoped advisory locks. The managed worker additionally uses session advisory locks to claim a batch quantum. Each import row commits its profile/account effects, encrypted credential envelope where needed, row outcome and counters together.

The lock implementation is documented in [core locking](../apps/core/db/locking.py), [allocation context](../apps/assignments/services/allocation_service.py), [booking context](../apps/bookings/services/booking_service.py) and [transfer context](../apps/assignments/services/transfer_service.py). Django atomic blocks roll back writes when an exception exits the block, with nested savepoints where applicable. The research fault scenarios verified exact group approval, group allocation and direct transfer rollback, while the reliability harness interrupted the second row of a worker transaction and verified resume from committed state. Locks and retry behavior depend on PostgreSQL. The results apply to the exercised failure points and interleavings. The database constraints complement transactional eligibility, capacity and stale-review checks. See the [research evidence index](research/CAMPUSDORM_RESEARCH_EVIDENCE_INDEX.md) for tested races and rollback boundaries.

## Import, audit and notifications

CSV/XLSX imports proceed through private upload, mapping, validation/preview, confirmation and saved row execution. The worker resumes persisted batches and rechecks authority. Identity writes and credential delivery envelopes are coordinated transactionally, with time-limited encrypted credential storage, recorded downloads and cleanup. See [import models](../apps/profiles/bulk_import/models.py), [worker command](../apps/profiles/management/commands/process_profile_imports.py) and [import operations](BULK_PROFILE_IMPORT.md).

Audit events retain actor, resource, institutional context and selected previous/new values through the [audit service](../apps/core/audit/services.py), which filters sensitive context. [Notification publication](../apps/notifications/services.py) records events for eligible recipients with deduplication. Reports query scoped operational data through [report policies](../apps/reports/policy.py) and selectors. These records support accountability and workflow awareness.

## Client interface and accessibility

CampusDorm uses server-rendered record URLs, explicit links and CSRF-protected mutation forms. GET filters and pagination retain meaningful context; dashboards should expose the same scoped population as their corresponding directory. Shared components provide readable status labels alongside color, keyboard-accessible record actions, contextual drawers, and operation feedback. Native routes and validation preserve functionality when JavaScript enhancement fails. Accessibility review includes keyboard and focus, narrow layouts, contrast, zoom, long content, reduced motion and spoken screen-reader behavior. The completed browser and automated observations have limited scopes, recorded in [testing](TESTING.md). Full manual assistive-technology acceptance remains open.

## Operation and limits

Deployment guidance covers the web process, database-backed import worker, scheduled housing/import maintenance, readiness and recovery. See [operation](OPERATIONS_RUNBOOK.md), [deployment](DEPLOYMENT_GUIDE.md), [backup and restoration](BACKUP_AND_RESTORE_RUNBOOK.md) and [release limitations](RELEASE_READINESS_DECISION.md). Controlled research evidence has its own revision and scope. Production capacity, institutional policy, accessibility closure and a clean final full-suite result remain unverified.
