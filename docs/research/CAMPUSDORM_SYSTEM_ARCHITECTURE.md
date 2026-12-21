# CampusDorm system architecture

CampusDorm is a modular Django monolith for institutional housing. Django serves HTML through templates and uses existing Bootstrap and JavaScript for interactive controls. PostgreSQL stores institutional records, workflow state and application sessions. Browsers submit requests to Django, where server-side authorization and validation determine which records a caller may see or change.

| Module | Responsibility |
| --- | --- |
| Accounts | Active identities, claim and authentication workflows, sessions and account roles |
| Profiles | Student and staff identities, admission and eligibility, enrollment, campus placement, building authorization and bulk import |
| University and Accommodation | University, campuses, buildings, floors, rooms, bed configurations and physical bed positions |
| Bookings | Booking periods, individual or group submissions, roommate consent, exact-bed holds and approval |
| Assignments | Administrative allocation, housing reservations, arrival, checkout, transfers, amendments and deadline processing |

Views coordinate requests, forms validate submitted fields, policies apply role and object scope, and selectors provide read models. Services own write workflows. Institutional IDs reside on profile records and connect to accounts. A student can act for their own identity subject to current account and housing policy. Building staff and managers have building-scoped powers, with separate permissions for executing allocation, preparing proposals and finalizing human-selected mappings. Global administrators control institutional placement. The Django administrative flag alone does not convey domain authority.

The database uses foreign keys for resources and lifecycle dependencies, constraints for intervals and active commitments, and durable status transitions. Campus placement and building authorization have start-inclusive, end-exclusive intervals. PostgreSQL exclusion constraints prevent overlapping authoritative campus intervals for a student and overlapping building intervals for one campus placement. Reviewed academic history remains available for reporting and is excluded from authoritative campus decisions.

## Allocation and lifecycle

For student bookings, the selected bed is explicit. A group request carries an exact participant-to-bed mapping and needs unanimous consent before it can hold beds. Approval consumes the holds and creates reservations within the same transaction. Physical check-in is separate. Administrative staff can run Automatic system selection, prepare a Recommended mapping from ranked rooms or prepare a Manual selection. Authorized finalization records the exact human-selected mapping. Advisory roster and inventory reads can become stale. Services recalculate eligibility, scope and bed commitments before writing.

PostgreSQL uses Read Committed in the measured environment. Django atomic blocks provide transaction and savepoint boundaries. Shared row locks allow simultaneous use of parent inventory and prevent incompatible reconfiguration. Exclusive row locks serialize writes on contested resources. The accommodation helper documents the building, floor, room, bed configuration and bed ordering. Workflow services acquire the relevant account, placement and workflow locks as well, then validate state after acquisition. Import identity coordination additionally uses transaction-scoped advisory locks. PostgreSQL releases locks when their owning transaction or applicable savepoint ends. Constraint enforcement complements service-layer coordination between holds and reservations.

Transfers preserve the source assignment while preparing or reserving the requested destination. Final physical movement is a later authorized transition. Eligibility or placement changes require explicit business decisions about an existing commitment. Deadline processing checks current state before releasing an expired hold or acting on an assignment.

## Background processing

Profile imports can enter a persisted queue after preview and confirmation. The implemented Django process_profile_imports management command drains queued or interrupted batches, rechecks confirmer authority and resumes using saved row state. Cleanup and booking and assignment deadline processing also have management commands. External scheduling can invoke these commands. The evidence for this checkpoint covers the synchronous identity import service and targeted lifecycle tests. It does not establish a worker deployment or scheduling reliability.

For the current implementation reference, including later reporting, audit and operational reliability work, see [current system architecture](../SYSTEM_ARCHITECTURE.md). This narrative retains its original historical research context.
