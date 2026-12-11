# V8 housing lifecycle design

V8 began on `feature/frontend-rebuild` at `49cea0528e9fea0d615dc66bd84c9e5a87ee2d34`. The workspace uses the existing CampusDorm shell. The private package supplied one direct reference and three inherited composition cues. Pages without direct references use derived designs.

## Route and role coverage

| Entry point | Scope, state and action |
| --- | --- |
| `assignment-list`, student | Current displays the student’s occupied stay first and any separate reservation. An open transfer still in proposal appears as a request. Approved destination reservations have their own ticket. History with `scope=all` includes current and closed records. |
| `assignment-list`, operations | Existing current/history, search, linked-record filters, campus/building choices and pagination. Staff have Arrivals, Overdue and Open transfers. Manager and administrator views also offer Deadline extensions, Checkout and Eligibility. The transfer queue stays within this directory. |
| `assignment-detail` | A canonical ticket with schedule, recorded status, scoped actions, history and related links. The booking origin anchor uses the existing V6 left drawer. Bed, allocation, student and transfer record links use the existing visibility checks. |
| `assignment-check-in`, `reservation-cancel` | Building workers and administrators use the existing arrival checks. Early arrival requires explicit approval. Ordinary reservations can be cancelled by a permitted actor, including the student owner. Cancellation releases the reservation and retains history. Transfer destinations use the transfer workflow. |
| `extension-request`, `extension-decide` | The owner requests a later deadline. A manager or administrator reviews the current and requested dates. The existing deadline and grace apply while pending. A closed or stale reservation still permits rejection where the decision policy allows it. |
| `checkout-request`, `checkout-decide` | The owner requests departure. A manager or administrator can reject or approve with verified physical departure. An open transfer blocks approval. |
| `transfer-request`, `transfer-decide`, `transfer-complete` | Compatible inventory is scoped by the assigned student and actor. Same-building requests are available under the existing student and worker policies. Managers decide and complete within their building. Cross-building and cross-campus moves require a global administrator. Approval reserves the destination while the source stays occupied. Physical completion closes the source and checks the student into the destination. |
| `transfer-cancellation-request`, `transfer-cancel` | A permitted student can ask to cancel. A pending cancellation blocks approval and completion. Authorized cancellation releases a destination reservation when present and retains the source stay. |
| `eligibility-decide`, `assignment-terminate` | Scoped managers and administrators review flagged assignments. Review preserves current occupancy. Termination requires confirmed physical departure and resolution of open transfers. |

## Data and presentation

- Current is reserved and checked-in assignments. History remains all visible assignments. Recorded dates come from the reservation and actual lifecycle timestamps. Count and paging cover the existing filtered assignment queryset. Open transfers are prefetched from scoped source rows. The database permits at most one open request per source.
- Arrivals are ordinary reservations within the inclusive campus-local grace window. An arrival can be scheduled for a future date. Overdue means the deadline is earlier than the campus date. Awaiting expiry means the last grace day has passed and deadline processing is pending.
- Transfer type is derived from location identity. The route uses room, bed, building and campus names. The proposal is based on the existing request record or the validated bed choice. The destination date uses the destination campus calendar. Timestamp offsets use the stored campus timezone at the recorded instant where shown with the shared formatter.
- Pending extensions, checkouts and transfers appear alongside the residence when present. Action forms retain bound Django fields, service errors, CSRF, canonical routes and existing redirects. No schema, service signature or dependency changes were made.

## Reference comparisons

| Private reference | V8 treatment |
| --- | --- |
| V8-01 transfer directory | Direct adaptation. Uses a compact bordered table, light headings, restrained status pills, requested date and right-aligned action. The route displays actual named locations. Review and move confirmation open the corresponding forms. |
| V8-02 bed inspection | Inherited cue for quiet label/value hierarchy, primary location and concise record guidance. V8 applies this to a full-page assignment ticket. The bed inspection drawer remains a carry-forward item. |
| V8-03 student desktop | Derived design. The residence leads and open requests occupy a narrower rail where applicable. |
| V8-04 student mobile | Derived design. The residence, schedule and permitted action lead, followed by request details. Transfer comparisons stack source before destination. |

## Verification

### PostgreSQL and project checks

- The complete serial PostgreSQL suite passed all 1,331 tests twice, in 607.748 seconds and 520.413 seconds. The final run followed the final focused suite and covered the browser-driven refinements. The 1,329 prior checkpoint tests were joined by two regressions for dual student commitments and transfer work actions. The existing cross-campus scope case also checks the work table.
- The final focused run after the layout and request-history refinements passed all 57 assignment, booking and shared component tests in 66.833 seconds. Django system checks and the migration dry run passed. Git whitespace and both shared JavaScript syntax checks passed.
- The transfer queue rendered with seven queries for one and four open requests. The assignment detail rendered with 12 queries for two and seven transfer history rows. Each measurement included the authenticated request and template. Queue rows prefetch the same scoped transfer set used by the existing work filter.

### Browser evidence

Chromium used separate local PostgreSQL databases, fictional records and actual student, staff, building manager and global administrator sessions. The preview used the repository’s pinned Bootstrap and Bootstrap Icons from a temporary local mirror. The app continues to use its configured asset URLs. Browser checks produced 38 V8 captures and seven V7 comparisons at 1440 × 900 desktop and 390 × 844 mobile, with additional reflow at 320 CSS pixels. The 200% Chromium tab zoom check used the browser’s tab zoom API. A 1440-pixel viewport gave a 720-pixel effective CSS width. Captures and original references remain outside Git. The local evidence includes the screenshot index, reference comparisons, measured query counts and 27 database assertion entries.

| Capture IDs | Observed workflow |
| --- | --- |
| Before 01–07 | V7 checkout archived at the exact checkpoint and rendered with equivalent synthetic fixtures |
| 01–04 | Empty student state, ordinary reservation, canonical ticket and occupied residence |
| 05–08 | Cross-campus transfer table, duplicate building options open, staff arrivals and both overdue states |
| 09–11 | Early check-in validation and manager extension work and review |
| 12–16 | Open mobile destination picker, stale selection rejected, pending proposal, scoped staff transfers and manager comparison |
| 17–21 | Distinct approved commitments, mobile destination ticket, physical move form and student history |
| 22–26 | Missing physical departure, eligibility, termination, cross-campus review and native filters with JavaScript disabled |
| 27–29 | Open-transfer checkout block, cancellation queue and valid rejection of a stale extension |
| 30–34 | Existing left booking drawer and canonical anchor fallback, empty filtered result, pagination and narrow reflow |
| 35–38 | Institutional ID search, canonical reservation cancellation POST with scripting disabled, transfer expiry and 200% Chromium tab zoom |

The browser exercised actual POSTs, including denied student check-in and staff transfer approval. A second building’s staff received 404 for a foreign assignment, and staff working at the source could not see a cross-campus destination. Escape closed the booking drawer and restored focus to its invoking link. Screenshots tested the enhanced filters and bed options in their open state. The preview asserted no document-level horizontal overflow in the captured viewports. The student history uses a list so its detail links stay visible at narrow widths.

### Observed database outcomes

| Operation | Verified result |
| --- | --- |
| Ordinary, early and overdue check-in | `CHECKED_IN` with an actual arrival and unavailable bed. Early approval recorded the approving manager. Last grace day allowed check-in. A reservation beyond grace returned 409, then deadline processing recorded `EXPIRED` and released the bed. |
| Extension | A pending request left the original deadline in place. Approval changed the deadline while preserving grace days. Rejecting a request after reservation cancellation preserved the cancelled record. |
| Transfer | A proposal created zero destination assignment records. Approval created `RESERVED` at the destination while the source stayed `CHECKED_IN`. Physical completion moved the records to source `CHECKED_OUT` and destination `CHECKED_IN` with equal actual timestamps. Both same-building and cross-campus approval and completion were verified. The cross-campus case used an existing placement. |
| Transfer cancellation and expiry | A student cancellation request left the approved destination reserved and blocked completion. Staff cancellation released the destination, preserved the reason and left the source checked in. The open transfer blocked checkout approval and termination before resolution. Processing an approved transfer at the synthetic campus midnight after its last grace day released the destination and retained the occupied source. |
| Checkout and termination | Rejection kept the bed occupied. Checkout approval recorded verified departure and released the bed. Confirmed termination recorded `TERMINATED` and released the bed. |
| Reservation cancellation and eligibility | Reservation cancellation retained the historical row and released the bed. Pending or rejected eligibility blocked arrival. Rejecting eligibility for a current resident preserved occupancy. |

The focused PostgreSQL suite additionally covers time-zone boundary instants, early physical moves, transfer expiry, stale and forged requests, and locking under concurrent operations. The browser used synthetic date fixtures for grace-day scenarios. A dedicated screen-reader session remains unverified.

## Deferred work

All VIS-01–08 and D01–D45, plus any later entries in the owner’s master register, carry forward. The private register remains the source of truth for individual entries. V8 records adoption on its own surfaces.

| ID | Carry-forward scope |
| --- | --- |
| VIS-01 | Floor-map bed drawer, navigation and focus evidence |
| VIS-02 | Floor-map room and bed arrangement, tiles, legend and alternate table |
| VIS-03 | Established booking drawer and protected credential receipt visual review |
| VIS-04 | Duplicate building labels across legacy surfaces |
| VIS-05 | Parent location context for legacy rows |
| VIS-06 | Short, unambiguous campus labels across legacy pickers |
| VIS-07 | Open picker styling and legacy adoption, including keyboard and native fallback |
| VIS-08 | Reference fidelity across previously delivered pages and final acceptance |

The full import replay, dedicated screen-reader and application-wide zoom checks, legacy no-JavaScript checks, capacity parity, security, scheduling, deployment and production-operations work remain recorded. V8 has no additional direct screenshots for the derived pages.
