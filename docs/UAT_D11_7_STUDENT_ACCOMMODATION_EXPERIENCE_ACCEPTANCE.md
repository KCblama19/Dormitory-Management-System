# UAT-D11.7 student accommodation experience

Baseline `776a782` on `feature/production-readiness`, following D11.6 and its 1,548-test PostgreSQL regression.

## Existing workflows and reuse

The student dashboard already used scoped booking snapshots and assignment selectors. Dated search already shared the exact-bed picker across solo and group requests. My Accommodation already prefetched open housing requests and used the same assignment records as reception. D11.7 builds on these entry points, the D11.3 notification preview and the D11.6 slip route. There are no schema changes.

## Student dashboard

The primary action follows this order.

1. A current stay or reservation opens My Accommodation. When a student has both an occupied transfer source and a reserved destination, both remain visible.
2. An open application or accepted booking invitation opens the booking. Multiple open records link to the booking workspace.
3. A pending invitation links to its response form. Open requests and invitations remain visible alongside a higher-priority action.
4. Eligible students with current or recorded future compatible designation can open discovery. Other students are directed to profile readiness. Missing campus, missing designation and incompatible or inactive buildings have specific explanations.

The dashboard links current reservations to the existing slip, gives completed stays a history link, and omits empty booking previews. The notification list and unread count reuse the same request-scoped inbox preview as the workspace bell. Rendering neither changes read state nor publishes events.

## Accommodation discovery

The initial individual discovery route reads effective campus and building authorization on the campus-local date. The current view includes compatible floors and rooms in that building, using the existing room restrictions and commitment predicates. A floor filter and direct room links are scoped to the same room set. The room view uses the shared bed-state labels and inventory tiles. Student identities are absent from inventory results.

Physical counts exclude retired positions. Uncommitted counts require an operational position with no active assignment or open booking hold. Open, upcoming and most recently closed periods use the campus timezone. A compatible future designation can prompt a dated search. The date-free view shows only current authorization.

A dated search continues through the individual or group selector and existing exact-bed picker. An arrival date remains required for review and submission. Search presents a snapshot. The booking service rechecks authorization, period, eligibility, conflicting commitments, selected beds and capacity on submission. Group consent and administrative approval retain their existing transaction boundaries.

## Booking and accommodation records

Student booking details and their drawers show submission, persisted decision or outcome, group consent and exact mapping where applicable, and the viewer's own assignment. Terminal booking outcomes stop at the recorded result. Approved reservations show their check-in deadline and awaiting-arrival status. Physical check-in is shown only when the assignment records it. Form review remains a pre-submission step. Individual details omit the participant table.

My Accommodation shows the assignment reference, hierarchy, recorded schedule and occupancy. Its current cards offer scoped checkout, transfer and extension entry points using existing policies and lifecycle predicates. The requests panel links to decisions and details. The student history tab shows ended assignments in pages of 25, including cancellation, expiry and termination. A completed transfer is labeled from its linked transfer record. Historical and current records retain distinct links and statuses.

## Verification

Verification uses PostgreSQL 18.6 with fictional records, ordinary planner settings, fsync disabled and a test-only MD5 password hasher. The final focused run passed 19 dashboard, discovery and coordinated-transfer migration rollback tests in 11.008 seconds. Django system checks, migration drift detection, syntax checks for all 17 JavaScript files and Git whitespace checks passed. A three-worker run exhausted PostgreSQL memory. The serial repeat passed all 1,552 tests in 413.346 seconds, including the rollback and concurrency suites. It used 24 MB shared buffers, 1 MB work memory and a 20-connection limit.

### Authenticated Chrome

Chrome 159.0.8154.107 rendered the dashboard, discovery, group booking detail, reservation and accommodation history at 1440, 768 and 390 CSS pixels without page-wide horizontal overflow. Captures use fictional accounts. The replay used Django-seeded sessions and exercised the student, building manager and building staff roles.

| Workflow | Observed evidence |
| --- | --- |
| Current discovery | Opened the authorized building and room inventory without a date. A future-dated student saw the readiness explanation without current inventory. |
| Individual booking | With page JavaScript disabled, tabbed through the native date control to the availability action, selected an exact bed, reviewed it and submitted the booking. |
| Group booking | Submitted explicit student-to-bed selections and observed awaiting confirmation. The invited student accepted through the native form and the group entered administrative review. |
| Approval and slip | The manager reviewed and approved both booking schedules. The solo student's approval showed awaiting physical check-in and opened the student's reservation slip. |
| Reception and history | Staff confirmed the solo arrival. The student saw an occupied residence and recorded check-in, submitted a checkout request and saw it pending. The manager confirmed physical departure and the student saw the checked-out record in History. |

Database checks confirmed two closed approvals, the original exact beds, the solo arrival and departure timestamps and approved checkout, two independent group reservations without arrival or departure timestamps, and zero open holds. The dashboard showed its unread count and recent notifications using the existing inbox preview. Browser and query-plan evidence were captured outside the repository.

### Query observations

In a compatible building with 40 rooms and 80 physical beds, both 20-row discovery pages used 18 HTTP-request queries each, including the workspace shell. The room-select plans executed in 3.97 ms and 2.20 ms, with 18.51 ms and 14.65 ms of planning time respectively. The dashboard used 20 HTTP-request queries for the student with a completed stay. The scoped assignment read for a student with a reservation planned in 2.23 ms and executed in 0.40 ms. These are local synthetic observations. Page-level timings also include count, inventory, authorization, template and shell work. The automated discovery query-growth test compared a one-room result with a five-room result.

### Remaining coverage

The browser replay covers the representative paths above. Other authorization, concurrency, transfer, expiry and rollback paths are covered by the PostgreSQL tests. Screen-reader verification, wider browser coverage and localization remain future work.
