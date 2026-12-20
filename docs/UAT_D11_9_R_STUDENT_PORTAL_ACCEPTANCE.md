# UAT D11.9-R student portal visual correction

Branch `feature/production-readiness`, baseline `0d01bf14f02c42f3dc1e3859b544d0fb634e8e20`. The four owner-supplied screenshots govern the content composition. The device reference is 2560 × 1600 physical pixels (1280 × 800 CSS pixels at 2× scale). All captures use a fictional authenticated student in an isolated PostgreSQL database.

## Visual acceptance evidence

| Page | Before (desktop) | After (desktop) | After (mobile) |
| --- | --- | --- | --- |
| Student dashboard | [Before](<C:/Users/abrah/.codex/visualizations/2026/12/20/01a29244-ac6d-7081-a477-ccb6f58bdc1a/student-portal/before-dashboard-1280.png>) | [After](<C:/Users/abrah/.codex/visualizations/2026/12/20/01a29244-ac6d-7081-a477-ccb6f58bdc1a/student-portal/after-dashboard-1280.png>) | [390px](<C:/Users/abrah/.codex/visualizations/2026/12/20/01a29244-ac6d-7081-a477-ccb6f58bdc1a/student-portal/after-dashboard-390.png>) |
| My accommodation | [Before](<C:/Users/abrah/.codex/visualizations/2026/12/20/01a29244-ac6d-7081-a477-ccb6f58bdc1a/student-portal/before-accommodation-1280.png>) | [After](<C:/Users/abrah/.codex/visualizations/2026/12/20/01a29244-ac6d-7081-a477-ccb6f58bdc1a/student-portal/after-accommodation-1280.png>) | [390px](<C:/Users/abrah/.codex/visualizations/2026/12/20/01a29244-ac6d-7081-a477-ccb6f58bdc1a/student-portal/after-accommodation-390.png>) |
| Find accommodation | [Before](<C:/Users/abrah/.codex/visualizations/2026/12/20/01a29244-ac6d-7081-a477-ccb6f58bdc1a/student-portal/before-discovery-1280.png>) | [After](<C:/Users/abrah/.codex/visualizations/2026/12/20/01a29244-ac6d-7081-a477-ccb6f58bdc1a/student-portal/after-discovery-1280.png>) | [390px](<C:/Users/abrah/.codex/visualizations/2026/12/20/01a29244-ac6d-7081-a477-ccb6f58bdc1a/student-portal/after-discovery-390.png>) |
| My booking | [Before](<C:/Users/abrah/.codex/visualizations/2026/12/20/01a29244-ac6d-7081-a477-ccb6f58bdc1a/student-portal/before-booking-1280.png>) | [After](<C:/Users/abrah/.codex/visualizations/2026/12/20/01a29244-ac6d-7081-a477-ccb6f58bdc1a/student-portal/after-booking-1280.png>) | [390px](<C:/Users/abrah/.codex/visualizations/2026/12/20/01a29244-ac6d-7081-a477-ccb6f58bdc1a/student-portal/after-booking-390.png>) |

The baseline captures use the committed templates and workspace CSS with the same fictional fixture scenario. Before-and-after comparison prompted an additional density pass that reduced duplicate headings, card padding and booking status detail height, restored the charcoal building accent, and moved discovery inventory guidance outside the building card. The final Chrome pass verified the four canonical page titles, 1280px and 390px viewport widths and no document-wide horizontal overflow. History tables retain local horizontal scrolling on mobile.

## Deviations and domain parity

- Dashboard uses the approximately 65/35 columns, current and latest booking cards, four factual summaries and notification descriptions. The primary page action still follows readiness, current booking and physical commitment. An approved closed request can appear as the latest booking, and past stays count completed physical departures. Existing invitation and attention sections appear when applicable. The accommodation actions and account disclosure add height compared with the reference.
- My accommodation uses the same two-column composition with actual assignment source, arrival facts, capacity, authorized checkout/transfer/reservation links and a short historical preview. Full history retains its existing scoped filters and pagination. The fixture has a current physical stay and no historical stays or open transfer requests, so those areas have truthful empty states. Group transfers and current-status filtering remain available.
- Discovery design shows one card for the authorized building, read-only campus/building context, a separate dated availability check, physical and currently uncommitted counts, booking period facts, and the native floor-filtered room directory. The card uses the charcoal accent. No external building, amenity, resident identity or speculative dated availability is added. Existing current/future placement and booking services are reused.
- My booking presents the selected current or latest request, lifecycle stepper, booking history preview and requested accommodation. Group participants are rendered only for group bookings. Physical arrival uses the assignment's recorded actual check-in, separate from approval. Booking and arrival record remains accessible in a native disclosure. Existing invitation, withdrawal, slip, accommodation and history actions retain their canonical routes. Campus, booking-period and timezone facts make the right panel taller than the sample.
- Shared CampusDorm shell, native typography and charcoal actions apply across the pages. There are no model, migration or domain service changes. Existing unrelated working-tree edits were excluded from this milestone.

## Checks

- Focused PostgreSQL regressions (dashboard, current accommodation discovery and housing lifecycle) and Chrome fixture test: 57 passed in 47.860 seconds. A final dashboard rerun after adding the policy-derived transfer link plus exact-viewport Chrome fixture test: 18 passed in 27.473 seconds.
- Django system check and migration drift check passed. Git whitespace check passed.
- The first final screenshot attempt ran out of disk space when creating the disposable database. Removing the temporary browser profiles resolved it. The final passes completed successfully. Chrome's server reported transient broken pipes when closed after screenshots, with every capture succeeding and the expected page titles recorded.
- Integrated PostgreSQL regression with the administrator correction: all 1,557 tests passed in 363.257 seconds (one serial run using an isolated PostgreSQL 18.6 cluster and test-only MD5 password hashing). The earlier administrator-only full regression is recorded in its acceptance report and predates this student correction.

Owner visual approval remains pending. No push or production data mutation was performed.
