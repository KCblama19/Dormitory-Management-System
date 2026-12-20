# UAT-D11.9-R administrator dashboard restoration

Baseline `4f1ba6c16c4a0450fd43a5cfaf893296f6660ab0` on `feature/production-readiness`, with the earlier dashboard at `57f3f1c`. The owner-provided administrator screenshot supersedes the administrator dashboard structure of D11.9. The previously completed manager, staff and student compositions retain their existing role-specific behavior and the D11.9 shell remains in use.

## Restored structure

The earlier dashboard had a control centre heading, five operational summaries, a compact bed-state strip and grouped occupancy selectors. D11.9 had reduced the primary strip to four cards and replaced the previous operational hierarchy with generic capacity and work panels. D11.9-R restores the heading, two metric strips and the broad left/narrow right workspace, then places campus and booking charts beside each other, building utilisation beside recent activity, and institution and operational totals last. The reference supplied no trustworthy data or business operations; the original visuals have been adapted to the CampusDorm domain and authorized routes.

## Data and interaction contracts

- Physical capacity excludes retired positions. Physical occupancy divides checked-in beds by non-retired physical beds with explicit denominator and a missing value when inventory is empty. Operational capacity excludes non-operational inventory using the same underlying inventory facts. Held, occupied and reserved counts remain independent of the bed condition. Uncommitted requires an operational position without an open hold or current assignment.
- The five primary cards expose physical/operational capacity, occupancy, pending booking review and allocation proposals, expected arrivals and open transfers. The secondary strip exposes uncommitted, active holds, reservations, occupants and unavailable inventory. Additional institutional totals include student profiles and campuses/buildings, holds with deadlines within the next 24 hours, and expected departures. No lifecycle state is changed by a dashboard visit.
- The floor selector is a native GET form with campus and building constrained by the selected parent. Floor tabs and room pagination preserve the selected hierarchy. The dashboard reuses the floor room grid and its existing semantic bed-state component and authorized canonical bed links/drawer. Twelve rooms per page are loaded with a single bed prefetch scoped to the selected floor. The existing floor inventory route and approved map are shared by the dashboard; the selected floor is linkable for full operations.
- Pending review and proposal previews use the existing dashboard queue selectors and authorized review destinations. Reception uses the same assignments and filters as the existing reception queue, ordered by schedule, limited to three arrivals and three departures. Only the existing reception routes execute lifecycle operations.
- The grouped campus chart uses physical, occupied and reserved bed counts on one scale with visible exact values. It and building utilisation preview the first five locations with bed records as in the established dashboard selector. Complete records remain available in the linked directories and report workspace. Booking status is grouped over all actual booking requests by the stored status, with visible counts and an empty state. The charts use inline data-driven SVG and local CSS; there are no new dependencies, CDN requests, or fabricated chart points.
- Recent activity uses the global-administrator audit access boundary and existing redacted domain-event presentation, limited to six events. The preview includes event title, resource type, role and timestamp; personal actor details remain on the existing authorized audit views. The dashboard does not fetch unrestricted legacy representation or detailed context.

## Reference comparison and verification

The supplied image uses a collapsed sidebar, a 65:35 primary workspace and a full-page vertical hierarchy. The restored desktop layout uses the existing user's sidebar preference and the same proportions, metric colors, paired chart panels and list-based activity. Actual CampusDorm controls include dependent campus/building selection and floor tabs, distinct reservation/hold counts, condition legend, canonical review links and an explicit 24-hour horizon for expiring holds. Existing notification and account links remain after the primary hierarchy. These differences preserve actual lifecycle semantics and user navigation.

The focused dashboard suite passed 16 tests in 9.517 seconds on an isolated PostgreSQL 18.6 cluster. The added checks verify forged cross-parent floor selection falls back within the chosen campus, actual booking distribution, global visibility, bed state and correct operational capacity, and that room preview query count remains unchanged when the selected floor grows beyond the 12-room preview. A further regression covers the populated reception lists, count parity with the reception queue and audit visibility. The cluster uses ordinary planner settings, test-only MD5 password hashing, 24 MB shared buffers, 1 MB work memory, 20 connections, bounded WAL and fsync disabled. The owner's database and environment were not mutated.

The authenticated fictional fixture contained three campuses, three buildings, 40 physical beds, 36 operational beds, one occupied, one reserved, one open hold, 33 uncommitted and four maintenance positions. The dashboard displayed one expected arrival and one expected departure, two booking requests in distinct recorded states and six recent audit events. The complete administrator HTTP request issued 42 SQL queries. The booking-review entry, allocation proposal directory, arrival and departure queues and an audit detail link all returned HTTP 200. The floor preview query-growth test was constant across its one-room and fourteen-room cases.

Chrome verification at 1440, 1280, 1024, 768 and 390 CSS pixels returned HTTP 200 without page-wide horizontal overflow or uncaught script exceptions. The 1440px full-page collapsed-sidebar comparison preserves the reference's visual sequence and relative widths. The full-page expanded capture also preserves the native shell preference. Smaller-width images capture their viewport; the layout reflows and remains scrollable. Automated axe scans at 1440 and 390 reported zero violations and manual-review flags for color contrast. Initial keyboard Tab displayed the visible skip link, the native GET selection of floor two showed four rooms, the native bed links remained available without JavaScript, and Enter/Escape opened and closed a bed drawer with focus restored.

Screenshots are in the task visualization directory's `d119r-captures` folder at `C:/Users/abrah/.codex/visualizations/2026/12/20/01a290f0-3a17-7e41-baad-c668564e8e9c/d119r-captures/`, including `administrator-1440-collapsed.png`, `administrator-1440.png`, `administrator-1280.png`, `administrator-1024.png`, `administrator-768.png` and `administrator-390.png`. All shown records are fictional.

## Final verification

| Check | Result |
| --- | --- |
| Focused dashboard tests, including dependent selection and bounded query growth | 16 passed in 9.517 seconds. The final full suite includes the additional reception-preview regression. |
| Initial full serial attempt | Stopped at test 59 because the new fictional student fixture exceeded the existing 10-character institutional ID limit. Corrected the fixture without changing domain validation. |
| Final full serial PostgreSQL regression | 1,557 passed in 363.275 seconds, including the three new dashboard regressions. |
| Django system and migration drift checks | Passed; no schema changes detected. |
| Static asset integrity | 154 manifest entries and 10 pinned vendor hashes verified. |
| JavaScript syntax | All 17 checked files passed. |
| Git whitespace | Passed. |

The serial test run, browser fixture and static collection were kept separate because disk space was constrained. Browser and test databases were disposable. Existing owner edits and data were preserved. Owner visual approval of the restored global administrator dashboard remains outstanding. This checkpoint does not establish production-release or full assistive-technology acceptance.
