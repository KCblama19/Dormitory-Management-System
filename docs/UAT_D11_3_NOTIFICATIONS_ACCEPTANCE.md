# UAT-D11.3 Notifications and operational awareness

Baseline `6183c1e74c740b8bd0cddd31d9e33323463122af` on `feature/production-readiness`. D11.2 reported 1,511 passing PostgreSQL tests.

## Existing implementation

The workspace showed a disabled bell and an unavailable notice in the account menu. No persistent notification inbox, event producers, delivery worker, unread indicators, read mutations or notification-specific tests were present. Booking and transfer invitations already existed as consent records. Queues, workflow status, Django messages and private worker logs conveyed outcomes in their own contexts. Existing booking and assignment deadline commands and the profile import worker provide the scheduled entry points.

## Event coverage

| Business event | Recipients | Destination |
| --- | --- | --- |
| Account claim and activation | Account holder | Confirmation in the feed |
| Building authorization recorded | Student | Own profile |
| Solo or group booking submitted | Applicant | Own booking |
| Group booking consent requested or recorded | Invitees receive the invitation. The organizer receives each recorded acceptance or decline. | Own booking with current consent actions |
| Solo submitted or group reaches unanimous consent and holds beds | Active managers of the requested building | Scoped booking detail |
| Booking approved, rejected, cancelled, expired or invalidated | Applicant and snapshotted participants where applicable | Own booking. Approval includes the reservation confirmation, including legacy fulfillment. |
| Administrative allocation proposal saved for review | Other active managers of the selected building | Scoped allocation detail |
| Administrative reservation finalized | Resident | Own reservation |
| Check-in or reservation cancellation recorded, reservation expired, accommodation terminated | Resident | Own accommodation record |
| Check-in deadline within two campus-local days, or enters grace overdue | Resident and active staff/managers of the assigned building | Reservation or approved transfer destination reservation |
| Scheduled departure within two campus-local days, or overdue | Active staff/managers of the assigned building | Occupied assignment |
| Checkout or deadline extension requested | Active managers of the building | Assignment with pending action |
| Checkout or deadline extension decided | Resident | Own assignment |
| Individual transfer proposed | Resident. Other local managers receive review work for same-building transfers. Other active global administrators receive review work for cross-building and cross-campus transfers. | Source assignment |
| Group transfer submitted for consent or consent response recorded | Each participant receives the invitation. The organizer receives decisions. | Own group transfer |
| Transfer batch pending review, including group transfers after unanimous consent | Other local managers for single-building batches. Other global administrators for cross-building batches. | Scoped transfer batch |
| Transfer approved, declined, cancelled or physically completed | Resident | Source assignment for decisions or destination assignment for a completed move |
| Transfer cancellation requested | Active same-building staff and managers | Source assignment |
| Student import completed, completed with errors, or interrupted by a job-specific application failure | Initiating administrator | Own import batch |

A group roster change has immediate membership under the existing rules and has no independent invitation workflow. The consent alerts apply to actual bookings and group transfers. Administrative decisions completed in the initiating operation generate the student outcome without a redundant review alert. Individual provisioning and import preview validation give synchronous feedback. Full database or worker availability failures remain on the existing private operational telemetry and alerting path. Staff import outcomes, account recovery, generic broadcasts, historical backfill, email/push delivery, polling, Chinese translation and changes to unrelated modules are outside this checkpoint.

## Reliability and authorization

- Services insert notifications inside the same PostgreSQL transaction as their successful state transition. A unique constraint on recipient, event and business occurrence makes publication idempotent independently of whether a notice has been read. Per-participant decisions and changed deadlines use distinct occurrence keys. Import interruption alerts are recorded after the failed row transaction rolls back and describe the interruption.
- Existing campus-local scheduler logic controls deadline evaluation. Reminder scans include up to two days ahead of each local date. Departure reminders leave occupancy and checkout decisions with the existing lifecycle services.
- The feed and mark-read endpoints require the active recipient. Scoped entries also require the current building and role. Only authenticated CSRF-protected POSTs change read state. Opening a notice is a GET and leaves read state untouched.
- A destination uses a fixed named route and a server-owned record key. Opening rechecks the current booking, assignment, transfer, allocation or import scope. Missing records return to the inbox with feedback. Existing destinations enforce their own access and action policies on every request.
- Notification text uses event copy marked for translation with no student names, credentials, exception details or free-form reasons. Histories retain the durable event and timestamp even when the related workflow finishes.

## Interface and query behavior

The shared shell now has a native disclosure bell with an exact unread badge, five recent entries, a full-feed link, and an empty state. Escape closes an open preview and returns focus to the bell when JavaScript is enabled. The full feed offers All and Unread, a 20-row history page, timestamps in the configured Django timezone and locale format, text unread labels, individual read actions and one mark-all action. Native form submissions produce the existing dismissible system feedback. The design uses a single neutral surface with separators, CampusDorm typography and a charcoal primary action. The referenced Notifications screenshot was unavailable in the attached files and local design references, so the composition follows the written reference requirements and current workspace styles.

The shared preview makes two notification queries when rendered, one for the unread count and one bounded to five rows. The Unread page shares its paginator count with the header. Feed rows require no related-record queries, and destination resolution runs only when opened. Recipient-first indexes support chronological history and unread retrieval. The migration adds one table without a data backfill.

## Verification

PostgreSQL 18.6 ran with ordinary planner settings, test-only MD5 password hashing and three regression workers. The isolated cluster disabled fsync for this disposable workload. The full regression passed 1,521 tests in 385.367 seconds and passed again in 339.458 seconds after the final import-worker adjustment, including the existing migration rollback cases. The final focused run passed 35 tests in 67.484 seconds, including the import workflow with an assertion for one completion notice across worker retries. Django system checks, migration drift checks, Node syntax checks for all 16 project scripts and Git whitespace checks passed.

Authenticated headless Chrome used fictional accounts and events created by the actual booking, allocation, deadline and transfer services in a separate disposable database.

| Account and viewport | Observed result | Capture |
| --- | --- | --- |
| Student, 390 × 900, JavaScript disabled | Opened the native bell, followed the feed link, filtered Unread and submitted Mark all read. Verified the unread empty state. | `d113-student-mobile-native.png`, `d113-student-native-empty.png` |
| Building manager, 850 × 900 | Verified booking and arrival entries, dismissed the bell from a focused preview link with Escape and verified focus returned to the bell. Opened the scoped booking detail. | `d113-manager-tablet.png` |
| Building staff, 1440 × 900 | Saw the scheduled arrival alert and opened its assignment. The booking decision alert was absent. | `d113-staff-arrival.png` |
| Global administrator, 1440 × 900 | Received a cross-campus transfer decision request and opened its source assignment. | `d113-admin-desktop.png` |

Screenshots and logs are in the task output directory. Browser verification covers representative workflows in Chrome. Focused tests cover other branch outcomes, forged or inaccessible records, and read-state isolation. Production scheduling, assistive technology replay and broader engine coverage remain outside this checkpoint.
