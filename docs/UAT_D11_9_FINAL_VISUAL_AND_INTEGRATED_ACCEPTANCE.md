# UAT-D11.9 final visual refinement and integrated acceptance

## Checkpoint and scope

Baseline `57f3f1ca5d39be50788153ba213e4a54f0be4532` on `feature/production-readiness`, following D11.7 and its reported 1,552-test PostgreSQL regression. The owner supplied `CampusDorm_D11_9_Visual_Reference.zip` as a binding visual implementation reference. The ZIP was extracted outside the repository. Its four dashboards, operational and student screens, stylesheet, interaction script, README and three rendered screenshots were reviewed in Chrome or directly from the supplied files.

The implementation adapts the shared Django components and existing CampusDorm identity. The prototype's demonstration records, role picker and simulated mutations were not imported. Pre-existing owner edits to the landing template, base CSS and profile navigation are preserved. D11.8 localization is deferred by explicit owner decision. No catalog, preference migration or language selector was added.

## Outstanding requirements reconciliation

| Requirement | Disposition and evidence |
| --- | --- |
| Institutional configuration, identity, placement and scope | Implemented and verified by the serial PostgreSQL suite and previous checkpoint evidence. Current browser acceptance covers representative provisioning and import entry pages; completion of every institutional browser workflow still needs owner acceptance. |
| Exact-bed booking, group consent and administrative allocation | Implemented in A2–A5, D11.1 and D11.2. Existing transaction and authority contracts remain applicable. |
| Physical reservation, reception, checkout, transfers and history | Implemented through D9 and D11.6–D11.7. The current reception refinement retains the approved selection and confirmation contracts. |
| Notification, audit, report and student experience | Implemented at D11.3–D11.7. Current visual refinement uses the existing scoped preview, event records, result schemas and data selectors. Owner visual acceptance remains outstanding. |
| Shared layout, compact floor positions and active controls | Refined in D11.9. The approved inventory map and contextual details remain the existing implementation. |
| Generation preview and submit limits | Corrected in D11.9, with focused regression evidence below. |
| Unexpected skip-link appearance | Not reproduced in the new keyboard, initial load, history and drawer replay. Existing accessible link and focus contract retained. |
| Localization | Deferred by owner. Unfinished shell language labels removed. |
| Independent booking-period pause | Requires owner policy on existing requests and holds. Existing schedule-derived states apply. |
| Reusable frontend guide | Delivered previously in `PRODUCT_FRONTEND_DESIGN_STANDARD.md`. |
| Screen reader, broader browser, zoom, password autofill and long-value review | Partially verified by the previous checkpoints. Current evidence is recorded below, and owner acceptance remains open. |
| Production release, recovery and deployment | Prior synthetic recovery rehearsal and packaged deployment have their own evidence. Institutional topology, security governance, off-host retention, restoration responsibility and release sign-off remain open. |

## Visual refinements and necessary deviations

- White sidebar, quiet institutional green selection, compact branding, charcoal primary actions, consistent table and panel spacing and neutral metric emphasis. Real CampusDorm destinations and the existing workspace jump search remain available. Role and scope determine navigation.
- Four summary metrics on the administrator and manager dashboard, compact real occupancy facts and role-specific decision and assignment lists. Shared notifications reuse the request-scoped preview, already used by the header bell. Student housing facts show the recorded floor, room, bed, schedule and current commitment, including reservation slips and concurrent transfer sources or destinations.
- Floor inventory table offers compact positions with authoritative state icons, text abbreviations, full accessible status names and detail links. Its 44px minimum position width accommodates touch and keyboard targets. Existing semantic colors, configured/physical bed counts, filters, and the approved physical inventory presentation are retained. The supplied schematic is not the application's map.
- Reception presents actual filtered queue counts, including recent operations, and preserves saved selection, review, print and confirmation. Native filter submission remains available. Audit uses real action and actor information. Reports retain their real category filters, CSV schema and print views. These workflows need additional information beyond the simplified prototype.
- The reference includes a demonstration role/state picker, fictional metrics and schematic report schemas. CampusDorm uses the authenticated role, actual records and server-side scope. The mobile reference screenshot also shows the prototype sidebar during its transition. The existing Bootstrap offcanvas remains the mobile navigation pattern.

## Generation defect

Floor generation previously limited a request to 10 rooms in the service and form while the building setup had a bound of 300 rooms and 1,200 beds. Its preview checked remaining floor slots but did not account for the batch limit. Floor generation now shares the existing setup limits. It locks the selected floor, checks the actor and floor state, validates remaining capacity and effective bed configuration under lock, and bounds total beds before room creation. The existing room creation service still allocates positions and creates the beds. The batch remains atomic. The form and preview reflect the same upper bounds, with the preview updating when the floor or configuration changes.

New regression coverage exercises 13 remaining positions and verifies all 14 room positions and 28 physical beds including the original room. Another test rejects a room count within the room limit when its bed total exceeds 1,200, verifying no room or bed is created. The existing excess-capacity, invalid-count and simultaneous generation checks remain. The concurrency test requires the competing batch either to obtain unique positions or to fail and roll back.

## Verification evidence

Verification uses a newly initialized disposable PostgreSQL 18.6 cluster on loopback, no changes to the owner database or `.env`, ordinary planner settings, 24 MB shared buffers, 1 MB work memory, a 20-connection limit, fsync disabled and test-only MD5 password hashing.

| Check | Observed result |
| --- | --- |
| Focused PostgreSQL accommodation, dashboard, notification and report tests | 61 passed in 22.288 seconds. Includes exact-capacity generation and concurrency, dashboard/notification scope and reports. |
| Complete serial PostgreSQL run, initial attempt | 1,553 tests executed in 302.836 seconds; failed with one failure and 134 errors during out-of-memory and disk-full conditions. The browser-test server had also been running. This is not a passing regression. |
| Complete serial PostgreSQL rerun | All 1,553 tests passed in 350.578 seconds after removing temporary browser/static resources and stopping the browser server. No parallel workers were used. |
| Final complete serial PostgreSQL regression | All 1,554 tests passed in 357.026 seconds, including the additional explicit excessive-bed-batch regression and the final visual corrections. No parallel workers were used. |
| Django system check | Passed. |
| Migration drift check | No changes detected. |
| JavaScript syntax | All 17 application scripts passed Node syntax checks. |
| Static asset integrity | 154 application manifest entries and 10 pinned vendor hashes verified. |
| Git whitespace | Passed on the final working and staged changes. |

### Authenticated Chrome and visual comparison

The initial browser run stopped during Reports when the simultaneous regression exhausted disk and memory. A separate browser rerun after the passing serial regression covered 19 representative pages at 1440, 1280, 1024, 768, 390 and 320 CSS pixels. All 114 combinations returned HTTP 200 without page-wide horizontal overflow or uncaught script exceptions. The set included all four role dashboards, a second student reservation state, floor Map and Table, reception, audit, reports, notification feed, slips, My Accommodation, My Bookings, discovery, booking-period form, student directory, allocation and bulk import configuration.

The reference and application captures were compared at desktop 1440px and mobile 390px. Desktop sidebar width, main heading position, neutral surfaces, four metric cards, two-column proportions and charcoal actions closely follow the reference. The existing contextual floor design preserves the glance panel, additional filters and record actions. State abbreviations were corrected to A (uncommitted), U (unavailable), X (retired), O (occupied), R (reserved) and H (held). Its legend now precedes the compact table. Staff dashboard panel stacking was adjusted after observing unused space in the first capture. The student housing view uses recorded location facts and status. Existing report schemas are wider than the prototype and maintain contained horizontal scrolling. Report summary labels and values now have valid definition-list grouping, correcting the two automated accessibility findings in the initial 38 scanned states. A further scan of the five corrected pages at six widths returned HTTP 200 without page-wide overflow or exceptions. Desktop and 320px axe scans of these corrected pages reported zero violations; calendar popup references remain manual-review flags.

The before reference is preserved in the extracted binding ZIP. Prior D10 captures provide historical CampusDorm comparison. Current evidence is stored outside the repository at `C:/Users/abrah/.codex/visualizations/2026/12/20/01a290f0-3a17-7e41-baad-c668564e8e9c/`, in `browser-final`, `browser-corrected`, `browser-audit-final`, `browser-workflows` and their corresponding JSONL results. Representative captures include `browser-final/dashboard-1440.png`, `browser-corrected/floor-table-1440.png`, `browser-final/dashboard-reserved-390.png`, `browser-corrected/reports-1440.png` and `browser-audit-final/audit-drawer-1440.png`. The disposable database contains fictional records only.

### Keyboard and operational browser replay

| Workflow | Observed result |
| --- | --- |
| Initial focus, skip link, fragment and browser Back | Initial focus was BODY, the link was outside the viewport and there was no fragment. Tab displayed the skip link; Enter moved focus to `main-content`. Browser Back removed the fragment and the skip link was not focused. The unexpected initial focus issue was not reproduced. |
| Mobile navigation and bed drawer | Keyboard opening, focus containment, Escape, visible 2px focus and return to the trigger succeeded. Native bed detail returned HTTP 200. |
| Native fallback and calendar | Native login, floor table, booking, allocation and import entry forms rendered without frontend enhancement. Keyboard calendar opened with an accessible dialog label, expanded state and focus inside after its opening event, and returned focus after Escape. Login validation summary received focus. |
| Audit drawer keyboard | The audit record opens in a 560px right-aligned dialog. After Bootstrap's opening transition, the close control receives focus and Escape restores focus to the originating record action. |
| Room generation | The actual modal opened and returned focus on Escape. A zero submission produced validation errors. The preview showed 13 rooms and 26 beds and successful submission returned to the selected floor. PostgreSQL confirmed 20 rooms and 40 physical beds, up from 7 rooms and 14 beds. |
| Group reservation | The first fictional group request correctly invalidated after a competing reservation. The second used different exact positions, reached unanimous consent and two holds, and the manager approved via the browser. Both holds closed into two exact reservations, with no substitutions. The organizer received 404 on the invitee consent route. |
| Reception and audit | Staff reviewed and confirmed one exact assignment from the reception queue. PostgreSQL confirmed one checked-in assignment, two reserved assignments, zero open holds and one physical-arrival audit record. Staff were denied the audit directory with HTTP 403. |
| Notifications, reports and export | Student marked the visible inbox as read, reducing unread entries from 11 to zero. Occupancy CSV returned HTTP 200 and the CSV content type with a header and result row. The printable occupancy report rendered HTTP 200. |

Full PostgreSQL regression provides the broader domain and security coverage, including provisioning, imports, account activation, all allocation methods, checkout, deadline handling, transfers, group lifecycle, scope, stale review and rollback. The representative actual browser interactions above establish the specific persisted states recorded, with broader owner walkthrough and screen-reader speech still outstanding. No WCAG compliance or production-release claim is made.

### Query observations

In the fictional post-workflow database with 20 rooms and 40 beds, the full authenticated request query counts were 26 for the administrator dashboard, 25 for the manager, 22 for staff, 19 for the reserved student, 13 for the floor table, 10 for occupancy reports, 15 for reception and 8 for the notification feed. The dashboard and other workspace pages used two notification queries (one unread count and one bounded preview), demonstrating reuse across header and dashboard. The feed used four notification reads for its preview and paginated results. These are synthetic local observations, not deployment latency or capacity estimates. The serial run also measured the 1,000-booking report fixture at 11 HTML queries and 5 CSV queries.

## Owner manual acceptance checklist

- Confirm that the dashboard, sidebar, actions and notification preview feel consistent across the four roles at desktop and mobile sizes. Exercise the jump search, collapsed sidebar, profile menu, bell and keyboard-only links.
- On a fictional floor with 13 remaining positions, select Map and Table, apply filters, navigate between floors, open a position, review the generation preview and submit exactly 13 rooms with two beds each. Excessive requests must fail without partial inventory. Verify the state legend and exact position identifiers.
- Test Tab to the skip link, Enter to main content, Back/Forward, modal and drawer dismissal and focus return. Verify no unexpected initial skip-link focus.
- Repeat the institution-to-student, individual/group consent-to-reservation, administrative allocation and physical housing workflows with fictional records. Review exact assignments, slips, reception batches, audit history, notification read state and scoped CSV/print output.
- Review mobile, keyboard, zoom and assistive-technology behavior before owner sign-off. Complete the institutional deployment and recovery gates separately.
