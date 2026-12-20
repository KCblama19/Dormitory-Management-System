# UAT-D11.6 reception and reservation slips

Baseline `26a64eb` on `feature/production-readiness`, following D11.5 and its 1,537-test PostgreSQL regression.

## Existing workflows and reuse

The assignment directory already showed ordinary arrivals, overdue reservations, and decision queues. It also supplied the scoped assignment lookup and campus-local deadline expressions. Approved exact-bed bookings and finalized administrative allocations both create authoritative assignments through their existing services. Assignment and booking details displayed the recorded accommodation but provided no dedicated printable reservation document.

Reception uses the existing check-in and checkout services. Eligibility, institutional placement, capacity, bed compatibility, early arrival approval and the deadline plus grace window keep their existing rules. Ordinary checkout requires a resident request. The existing decision approves that request and confirms physical departure in the same operation. Reception has no termination action. Pending requests can still be reviewed or rejected through the assignment workflow.

## Queues and access

| Audience | Reception | Arrival | Departure | Slips |
| --- | --- | --- | --- | --- |
| Active global administrator | System-wide | Normal and explicitly approved early check-in | Approve a request and confirm physical departure | System-wide |
| Active building manager | Assigned building | Normal and explicitly approved early check-in | Approve a request and confirm physical departure | Assigned building |
| Active building staff | Assigned building | Normal and explicitly approved early check-in | Read the queue and see when a manager decision is required | Assigned building |
| Active student | Unavailable | Existing student workflow | Submit their existing checkout request | Own individual assignment only |
| Inactive or unassigned operator | Unavailable | Unavailable | Unavailable | Unavailable |

The four queue counts follow the applied filters. Expected arrivals show current reservations through the local deadline. Overdue arrivals start after that deadline, distinguish the grace window from a closed window, and retain reservations awaiting the existing expiry process. Expected departures show occupied assignments with a planned departure or pending student request. A planned date carries no release authority, and the lifecycle has no overdue-departure transition. Recent operations show the latest recorded arrival or departure per assignment for the preceding seven campus-local calendar dates, including today.

The 25-row queues use scoped database predicates, joined hierarchy reads and bounded result sets. The campus and building controls reuse the D11.1 relationship and server validation. The student search accepts names and institutional IDs, and the room or bed search accepts the inventory references. Group links filter the exact allocation attached to a group booking or group administrative allocation. Date labels use campus calendars and established UTC offsets.

## Confirmations and transfers

Selections are retained in the authenticated session by arrival or departure operation. Paging saves the current checkboxes. The explicit Save selection action preserves choices before changing filters, and Review selected lists each saved student and exact bed, including selections from other pages. Group selection adds eligible displayed members when requested. Individual review operates on its own selected assignment. Group membership never determines whose lifecycle changes.

The 50-assignment cap matches the current bulk-transfer limit and bounds database lock time. A 15-minute signed review binds the operator, operation, student, exact assignment, physical hierarchy, schedule and pending checkout request. Confirmation locks students and the accommodation hierarchy by tier in primary-key order, then locks assignment rows in primary-key order. It rechecks current actor authority and calls the existing locked lifecycle services inside one transaction. A stale or ineligible assignment aborts the transaction and identifies the affected record. The audit and notification writes already made by the services roll back with the batch. A repeated confirmation encounters the changed assignment state and adds no duplicate event.

An approved transfer destination appears with its transfer context and links to existing completion when the actor may perform it. The ordinary arrival service rejects transfer destinations. Open transfers also block ordinary checkout of the source. Physical transfer completion retains its existing source and destination checks, including any applicable batch or group workflows.

## Reservation documents

The slip reads the assignment, the institutional student record and the university attached to the physical campus. It uses the existing assignment reference and shows the exact location, planned arrival, deadline and grace cutoff, lifecycle status, arrival instructions and campus-local generation timestamp. Closed windows, cancelled or expired reservations, completed stays and current occupants carry their recorded status and context. A printout is a point-in-time document. Reception reads the current database state for its decisions.

Assignment details, My Accommodation, approved booking details, allocation results and reception arrivals link to the individual view. The allocation action and explicitly selected sets produce one A4 sheet per assignment. The individual route checks assignment visibility. Multi-student printing is available to authorized operations personnel and uses the same scoped records. Each sheet only contains the named student and their own accommodation fields. The browser handles printing and Save as PDF. Reading a slip is side-effect free.

## Verification

All verification used fictional accounts and disposable PostgreSQL databases. Django system checks, migration drift detection, JavaScript syntax checks for all 17 scripts and Git whitespace checks passed.

The 11 reception tests and the existing coordinated-transfer migration rollback test passed in 53.999 seconds. They cover queue scope and campus dates, pagination and saved selection, explicit early and physical departure confirmation, exact bed mappings, duplicate and forged submissions, overlapping individual and bulk check-in, stale confirmation and transaction rollback, partial group arrival and departure, transfer routing, print access and isolation, and lifecycle audit and notification consistency.

The full PostgreSQL 18 regression passed all 1,548 tests in 554.025 seconds with three workers. The disposable cluster used ordinary planner settings, disabled fsync and test-only MD5 password hashing. Production configuration and migration history were unchanged.

Authenticated headless Chrome exercised the administrator, building staff, building manager and student workspaces. Reception fit the document at 1440, 768 and 390 CSS pixels. Chrome generated a two-page PDF from the group allocation's print view. With scripting disabled, staff opened individual review, used the keyboard to select the confirmation checkbox and checked in one group member. Staff checked in a separate administrative reservation with the checkbox review. Students opened their own slips from My Accommodation and submitted checkout requests. The manager confirmed physical departure for both selected students in one batch. Direct database checks confirmed both checked-out assignments retained their original bed references and timestamps and the absent roommate retained their exact reservation.

The browser fixture created the roommate reservations through booking submission, participant consent and manager approval, and the separate reservation through automatic allocation.

## Remaining boundaries

Scheduled reservation expiry and reminders continue through the existing commands. No schedule-driven departure or occupancy release was added. Student experience redesign, Chinese localization and public document verification are outside this checkpoint.
