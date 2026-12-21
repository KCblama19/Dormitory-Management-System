# Current system architecture

**Implementation reference:** 01c16af88a3382940ed84e48e3c50f42d23407fd. This document describes the committed implementation. Existing owner working-tree visual changes are outside this reference.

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

Views orchestrate HTML form submissions and GET reads. Forms validate input. Policies apply domain scope, selectors provide reusable reads, and write services coordinate persistence. Django templates and Bootstrap provide the interface, enhanced by vanilla JavaScript. PostgreSQL is the supported database.

## Institution and data model

~~~mermaid
flowchart TD
    U[University] --> C[Campus]
    C --> B[Building]
    B --> F[Floor]
    F --> R[Room]
    R --> Bed[Bed]
    BC[Bed configuration] --> R
    User --> Student
    User --> Staff
    Staff --> B
    Student --> E[Enrollment and academic reference]
    Student --> CP[Campus placement]
    CP --> C
    CP --> BP[Building placement]
    BP --> B
    Student --> Participant[Booking participant]
    Request[Booking request] --> Participant
    Participant --> Hold[Booking hold]
    Hold --> Bed
    Student --> Assignment
    Assignment --> Bed
    Student --> Member[Allocation request member]
    Allocation[Allocation request] --> Member
    Assignment --> Transfer[Transfer request]
~~~

The diagram shows primary conceptual relationships. The ORM and migrations define exact cardinalities and optional fields. Academic references and enrollment are optional for housing. Campus and building placements are effective dated intervals, with end-exclusive boundaries. Academic years classify records and do not automatically terminate housing eligibility. Building authorization must be compatible with the effective campus and housing policies. It does not reserve a bed.

## Authority

The [policy package](../apps/core/policies/) applies current account status and institutional role. Global administrators authorize campus and building placements. Managers and staff operate within their assigned building, with separate powers for execution and approval. Students act through their own identities and effective housing eligibility. The actor helper reloads current authority and can hold it through a protected transaction. Reports, audit and notification queries enforce audience or resource scope. Read permissions and write decisions are evaluated server-side.

## Booking and allocation

- Individual and group student booking requests carry explicit bed selections. Group participants consent before holds are acquired. A final authorized approval validates exact holds, creates reservations and consumes holds atomically. Booking periods are schedule-derived.
- Administrative allocation offers Automatic system-selected execution, Recommended suggestions and Manual exact mapping. Human-selected staff proposals require authorized manager/global administrator finalization. A final decision revalidates the reviewed mapping and current eligibility. All operational buildings support these methods.
- Roommate membership and consent are modeled separately from physical bed occupancy.

See [booking service](../apps/bookings/services/booking_service.py), [allocation service](../apps/assignments/services/allocation_service.py), [booking operations](BOOKING_OPERATIONS.md) and [assignment operations](ASSIGNMENT_OPERATIONS.md).

## Assignment lifecycle

A reservation commits a bed but remains distinct from checked-in occupancy. The arrival workflow, checkout, deadline extension, reservation cancellation and transfer operations retain dated history. Transfer approval can reserve a destination while the source remains occupied. Physical completion records the source transition and destination assignment. Direct, individual, bulk and consented group transfer paths use explicit mapping and revalidation. Changes in institutional eligibility or placement trigger review where applicable, preserving physical housing until an authorized lifecycle decision.

## Transactions and integrity

The assignment, booking and transfer services use Django atomic transaction boundaries, shared/exclusive PostgreSQL row locks and revalidation after lock acquisition. [Lock helpers](../apps/core/db/locking.py) require an enclosing transaction, and [actor locking](../apps/core/policies/actor.py) uses shared NOWAIT locks with conflict feedback when authority is being modified. Inventory writes follow documented resource ordering. [Identity coordination](../apps/core/db/identity_locks.py) uses transaction-scoped advisory locking. PostgreSQL enforces the following representative invariants:

| Invariant | Model source |
| --- | --- |
| Non-overlapping authoritative campus and building intervals | [Campus placement](../apps/profiles/student/models/campus_assignment.py), [building placement](../apps/profiles/student/models/building_placement.py) |
| At most one open hold per bed and participant, valid closure | [BookingHold](../apps/bookings/models/booking_models.py) |
| At most one reserved/checked-in assignment per bed and valid lifecycle/origin state | [Assignment](../apps/assignments/models/assignment.py) |
| Unique reviewed allocation members and transfer consent targets | [Allocation member](../apps/assignments/models/allocation_request_member.py), [Transfer batch](../apps/assignments/models/transfer_batch.py) |
| Recipient/event/key uniqueness for notifications | [Notification](../apps/notifications/models.py) |

Cross-table conflicts between holds and assignments also require service-level coordination. The database constraints complement transactional eligibility, capacity and stale-review checks. See the [research evidence index](research/CAMPUSDORM_RESEARCH_EVIDENCE_INDEX.md) for tested races and rollback boundaries.

## Import, audit and notifications

CSV/XLSX imports proceed through private upload, mapping, validation/preview, confirmation and saved row execution. The worker resumes persisted batches and rechecks authority. Identity writes and credential delivery envelopes are coordinated transactionally, with time-limited encrypted credential storage, recorded downloads and cleanup. See [import models](../apps/profiles/bulk_import/models.py), [worker command](../apps/profiles/management/commands/process_profile_imports.py) and [import operations](BULK_PROFILE_IMPORT.md).

Audit events retain actor, resource, institutional context and selected previous/new values through the [audit service](../apps/core/audit/services.py), which filters sensitive context. [Notification publication](../apps/notifications/services.py) records events for eligible recipients with deduplication. Reports query scoped operational data through [report policies](../apps/reports/policy.py) and selectors. These records support accountability and workflow awareness.

## Operation and limits

Deployment guidance covers the web process, database-backed import worker, scheduled housing/import maintenance, readiness and recovery. See [operation](OPERATIONS_RUNBOOK.md), [deployment](DEPLOYMENT_GUIDE.md), [backup and restoration](BACKUP_AND_RESTORE_RUNBOOK.md) and [release limitations](RELEASE_READINESS_DECISION.md). Controlled research evidence has its own revision and scope. Production capacity, institutional policy, accessibility closure and a clean final full-suite result remain unverified.
