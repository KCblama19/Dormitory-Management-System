# V6 allocation, assignments and booking tickets

Started on `feature/frontend-rebuild` at `5ec350f40e2776caa4fb6260f208839bf09dab41`. The three specification documents and seven private images were inspected and matched to the supplied ZIP. The repository uses `FRONTEND_DESIGN.md` for the frontend specification. The V6 package defines this milestone.

## Coverage and interaction

| Surface | Behavior and role boundary |
| --- | --- |
| Allocation Queue and History | Existing building-scoped access. Queue shows requests with unresolved members, including partial results. History includes the full scoped set. Search matches institutional IDs, member names or the full request UUID. Member search uses EXISTS, so a group appears once and the outcome counts still include its entire roster. Source, strategy, type, building and status filters combine with search. |
| Preparation and proposal review | Existing strategy-specific individual, group, recommended and manual workflows. Candidate loading is a GET. The POST still validates the selected building, candidate cap, schedule, permissions, group consent and manual formset. The approval page renders the real snapshot mapping and uses the existing hidden snapshot. |
| Assignment Current and History | Current includes Reserved and Checked in. History includes the full authorized set. Administrators get campus and building choices and retain exact deep-linked student filtering. Staff search is limited to visible assignment rows. Students see their own records and status filter. Room and bed deep links remain available through existing record links. |
| Assignment record | The reservation puts its arrival schedule and campus-local deadline before actions. Existing lifecycle, eligibility, transfer and history visibility govern the available actions. Profile, bed, allocation and booking links use the related authorized views. |
| Booking drawer and full page | Staff, manager, administrator and student entry points use the canonical detail view. The fragment takes the same scoped lookup and context as the page, adds private no-store caching and varies on the drawer header. The native modal dialog makes the workspace inert and restores focus on close. The location and list filters stay in place. Action links still navigate to existing forms. |
| Enhanced select | A native named select owns each value. The combobox exposes focus, selection, search and validation state. The option list is positioned in the browser top layer, including for inserted manual rows. Browser support and JavaScript determine whether enhancement is available. |

A directory footer counts filtered records in the active scope. Allocation outcomes count members by actual status. A proposed bed remains a proposal until confirmation. Booking holds retain their own status and do not appear as assignments.

## Reference comparison

| Reference | Result | Comparison and screenshot evidence |
| --- | --- | --- |
| V6-01 open building filter | Adapted | Replaces the reported native-popup defect in V6. The white anchored list uses a green selected state, a checkmark and short names. `v6-building-options-1440.png`, `v6-building-search-keyboard-1440.png`. |
| V6-02 building directory | Matched composition | Keeps the toolbar, compact headings, bordered table and count in one panel. Building and campus context distinguish the two fictional Birch Hall records. `v6-allocation-queue-1440.png`, `v6-building-options-1440.png`. |
| V6-03 open floor filter | Adapted in V6, legacy deferred | Allocation choices show the building and campus together. Bed choices include the room and building hierarchy. The V5 floor directory remains in the carry-forward register. `v6-building-options-1440.png`, `v6-manual-dynamic-open-1440.png`. |
| V6-04 bed inspection | Adapted | The booking record opens at the requested left edge with a dimmed workspace, compact identity and grouped facts. The 448 px desktop drawer uses a fixed header and footer around a scrolling body. It uses actual booking actions. The bed inspection redesign remains V9. `v6-booking-ticket-admin-1440.png`, `v6-booking-ticket-student-390.png`. |
| V6-05 booking groups | Adapted and deferred | The compact participant, consent and hold rows inform the ticket. The group directory remains V7. `v6-booking-ticket-group-participants-1440.png`. |
| V6-06 holds | Adapted and deferred | The assignment directory adopts the restrained table and text-bearing states. Its Reserved records represent confirmed assignments. The actual hold state stays with its booking. `v6-assignments-current-1440.png`, `v6-reservation-detail-1440.png`. |
| V6-07 transfers | Matched table treatment, workflow deferred | Right-aligned record actions, compact headings and thin separators inform both directories. The existing lifecycle flows remain available for V8. `v6-assignments-history-1440.png`, `v6-allocation-queue-1440.png`. |

The package has no direct reference for allocation preparation or approval. The desktop context rail keeps policy, dates and proposal consequences adjacent to the work. On mobile the context precedes the inputs. Evidence includes `v6-automatic-1440.png`, `v6-automatic-group-1440.png`, `v6-recommended-1440.png`, `v6-manual-1440.png`, `v6-recommended-review-1440.png` and `v6-manual-review-1440.png`.

The toolbar and related actions follow established data-table guidance. Booking facts and the proposal review use grouped summaries and linked ancestors. Icon labels stay visible for decisions with consequences. [Carbon data table](https://www.carbondesignsystem.com/building-blocks/core/components/data-table/guidelines) · [GOV.UK summary list](https://design-system.service.gov.uk/components/summary-list/) · [GOV.UK check answers](https://design-system.service.gov.uk/patterns/check-answers/) · [GOV.UK breadcrumbs](https://design-system.service.gov.uk/components/breadcrumbs/) · [NN/g icon usability](https://www.nngroup.com/articles/icon-usability/)

The control interaction follows WAI guidance for combobox selection, dismissal and modal focus. [WAI combobox pattern](https://www.w3.org/WAI/ARIA/apg/patterns/combobox/) · [WAI modal dialog pattern](https://www.w3.org/WAI/ARIA/apg/patterns/dialog-modal/)

## Carry-forward acceptance register

All prior D01–D42 remain active until independently closed. The original private register remains outside Git.

| ID | Requirement and target | Closure evidence |
| --- | --- | --- |
| VIS-01 | V9 floor-map bed inspection drawer with authorized detail and management links | Desktop and mobile open drawer, focus, dismissal and role checks |
| VIS-02 | V9 floor and room bed arrangement, compact tiles, legend and actual states | Compare the originals and retain the table alternate and real geometry and status |
| VIS-03 | V6 booking ticket and V9 credential receipt presentation | Booking left drawer and protected receipt review without capturing credential values |
| VIS-04 | Disambiguate duplicate building names in V6 and later in legacy choices at V9 | Duplicate synthetic names, campus context and correct IDs |
| VIS-05 | Include parent context in floor, room and bed rows in V6 and legacy surfaces at V9 | Distinguish duplicate building and room codes with scoped navigation |
| VIS-06 | Use short campus labels in V6 and legacy surfaces at V9 | Disambiguation on collision, explicit empty option labels and canonical IDs |
| VIS-07 | CampusDorm open option lists in V6 and legacy conversion at V9 | Open option captures, native fallback, keyboard operation, dynamic rows and overflow checks |
| VIS-08 | Reference fidelity for each milestone and older surfaces at V10 | Reference comparison and screenshots with reasons for adaptations |

The prior screen-reader, zoom, JavaScript-disabled and full browser import replay gaps remain open where unverified. The existing security, deployment/CDN, availability parity, scheduled jobs and feature-scope decisions are carried forward. Booking discovery, submission and roommate workflow changes belong to V7. Transfer and housing lifecycle form redesign belongs to V8.

## Verification

- Django system check passed.
- PostgreSQL migration dry run reported no changes.
- The targeted serial PostgreSQL run passed all 53 assignment, booking and frontend-component tests in 68.119 seconds. This repeat followed the final assignment search, campus filter and booking ticket query changes. The earlier run also passed all 53 tests.
- The baseline serial PostgreSQL run executed 1,325 tests and recorded eight errors after Windows ran out of space. PostgreSQL reported `DiskFull` and subsequent fixture cleanup failures. This run cannot establish a fresh green V5 baseline.
- The first V6 serial regression discovered 1,327 tests and stopped after running 560 with 70 database errors during disk exhaustion. The two additional tests cover scoped allocation search and protected booking ticket responses.
- After reclaiming the temporary preview resources, the serial PostgreSQL retry passed all 1,327 tests in 459.389 seconds.
- Chromium evidence uses synthetic records in a separate PostgreSQL database. Screenshots and private references remain outside Git.

The commands used the repository virtual environment and Django's PostgreSQL test databases. The focused and V6 regression invocations set distinct `DATABASES["default"]["TEST"]["NAME"]` values in the test process.

```powershell
.\venv\Scripts\python.exe manage.py check
.\venv\Scripts\python.exe manage.py makemigrations --check --dry-run
.\venv\Scripts\python.exe manage.py test apps.assignments apps.bookings apps.core.tests.test_frontend_components --noinput --parallel 1
.\venv\Scripts\python.exe manage.py test --noinput --parallel 1
node --check static/js/enhanced-select.js
node --check static/js/record-drawer.js
git diff --check
```

| Screen or interaction | Screenshot files |
| --- | --- |
| Directory states and filters | `v6-allocation-queue-1440.png`, `v6-allocation-collapsed-1280.png`, `v6-allocation-filtered-empty-1440.png`, `v6-building-options-1440.png`, `v6-building-search-keyboard-1440.png`, `v6-building-options-390.png` |
| Assignments and actual member outcomes | `v6-assignments-current-1440.png`, `v6-assignments-history-1440.png`, `v6-reservation-detail-1440.png`, `v6-allocation-member-outcomes-1440.png` |
| Booking tickets | `v6-booking-ticket-admin-1440.png`, `v6-booking-ticket-manager-1440.png`, `v6-booking-ticket-staff-1440.png`, `v6-booking-ticket-student-1440.png`, `v6-booking-ticket-student-390.png`, `v6-booking-ticket-group-participants-1440.png`, `v6-booking-ticket-closed-1440.png` |
| Dynamic form, validation and fallback | `v6-manual-dynamic-open-1440.png`, `v6-manual-390.png`, `v6-automatic-validation-1440.png`, `v6-native-fallback-390.png`, `v6-booking-full-page-no-js-390.png` |

Chromium verified 1440 px desktop, 1280 px collapsed navigation and 390 × 844 mobile. The script selected a duplicate building by searching for its campus, moving with Arrow Down and committing with Enter. Escape restored the value and focus for the select and restored the invoking link for the drawer. The browser exercised touch opening, dynamic-row options, bound server validation and a canonical booking link with JavaScript disabled. The small-screen captures fit their document width. A dedicated screen-reader session and platform-level 200% browser zoom were outside the verified checks.
