# V7 booking and roommate groups

Work began on `feature/frontend-rebuild` at `adf8db859d59f8a1cde55a3bf3a317147088b3d5`. The private specification, reference index, carry-forward register and five screenshots are the visual inputs. The repository's models, policies, services and forms determine eligibility, data, deadlines and actions.

## Route coverage and data

| Surface | Source and behavior |
| --- | --- |
| Find accommodation | `student_booking_create` uses a read-only discovery stage. `discover_rooms` applies the dated placement, compatible gender and population, open-period and commitment rules. `discovery_buildings` aggregates over the entire compatible room queryset before paginating the building results. Operational places are operational beds in those rooms. Available places exclude active holds and housing commitments. Discovery renders capacity only. |
| Individual and group entry | The existing create routes retain date, building-name search, exact scoped building ID, group and room values as applicable. Only eligible IDs can populate the summary. Students choose rooms. The period form retains the open period's canonical ID and shows the opening and closing times in the campus timezone. The POST uses the existing Django forms and service transactions. |
| Saved roster and invitation | Organizer-scoped create and edit keep institutional IDs as strings. Booking uses the signed roster review and snapshot. Failed snapshot submissions require a fresh review page before resubmission. The invitation page uses the participant snapshot, deadline and explicit response. Resolved invitations lead to the read-only booking record. Group holds begin only after unanimous acceptance and whole-group revalidation. |
| My bookings | Applications, invitations and closed history retain their existing scope. The list names check-in and the applicable consent or hold deadline. Closed history shows the closure timestamp. The left drawer and full-page details retain the protected canonical lookup. |
| Building queues and periods | Staff and managers enter their assigned building. Administrators choose by campus-qualified building label. Queue filters apply within the existing building and tab scope. Applicant search covers name terms or exact institutional ID, and request type and scoped period can be combined. Consent counts aggregate booking participants and retain one row per request. Periods display their state and campus-local times. |
| Staff reviews and holds | The ticket and operation context show real bed holds with acquisition time and optional closure time and reason. The request's stored deadline is shared context. Existing approval, prepare and confirmation routes keep their policy and signed proposal checks. Assignments appear after reservation creation. |

The summary follows the existing [check answers pattern](https://design-system.service.gov.uk/patterns/check-answers/). The room link is keyboard operable, and the selected state is expressed in text and styling. The invitation uses native radios and shared inline errors. [Selectable tile guidance](https://www.carbondesignsystem.com/building-blocks/core/components/tile/accessibility) · [Radio guidance](https://design-system.service.gov.uk/components/radios/) · [Error message guidance](https://design-system.service.gov.uk/components/error-message/) · [Use of color](https://www.w3.org/WAI/WCAG22/Understanding/use-of-color)

## Reference comparison

Desktop browser viewport was 1440 × 900. Mobile viewport was 390 × 844. Captures use fictional records in a separate local PostgreSQL database. Filenames are relative to the V7 browser evidence directory. The primary references compare the workspace content, whose shell and navigation remain CampusDorm V6.

| Reference | Matched | Adaptation and rendered evidence |
| --- | --- | --- |
| V7-01 discovery | Student eyebrow, heading and primary action, white filter panel, three-track cards with dark top accent, campus line, green availability badge, compact metric wells and aligned buttons | Date and building name determine the search, and each card offers one contextual room-selection action. Paired metrics describe eligible capacity. `02-discovery-results-desktop.jpg`, `24-discovery-results-mobile.jpg` |
| V7-02 individual | Numbered sections, nested room options and right summary with equal mode controls and navy active state | Check-in and eligible building replace prototype fields. The anonymous strip counts capacity and the whole room is the selection target. Booking period and actual student identity occupy the review panel. `03-individual-unselected-desktop.jpg`, `04-individual-selected-desktop.jpg`, `05-booking-period-open-desktop.jpg` |
| V7-03 group | Same two-column composition with selected group mode and a distinct room selection | Group roster and exact party size drive eligibility. A navy room outline and text carry the selection. The signed roster review and consent explanation sit beside submit. `10-group-selected-desktop.jpg`, `11-group-selected-mobile.jpg`, `12-booking-period-open-mobile.jpg` |
| V7-04 group consent table | Compact, bordered operational table with applicant, consent progress and text status | The consent tab appears within the scoped building queue. It includes request date, deadline and existing ticket access. `16-admin-group-consent-queue-desktop.jpg`, `17-admin-group-ticket-left-desktop.jpg` |
| V7-05 holds table | Compact headers, restrained status badges and timestamp columns | Holds appear on the scoped booking and review forms. Real bed labels include their location. Deadline, acquisition and closure are shown from the request and hold records. `19-admin-holds-full-page-desktop.jpg`, `31-group-confirmed-desktop.jpg` |

## Browser evidence index

Captures are stored outside the repository in the local `v7-booking` evidence folder. The five source files and side-by-side comparisons remain private. The full-view and content crops were compared at equal content widths. The source files are 2048 × 1280 for V7-01, V7-04 and V7-05, and 1773 × 2048 for V7-02 and V7-03. Browser captures have native CSS-pixel widths of 1440 and 390, or 1424 and 374 when a full-page capture excludes the scrollbar.

| Check | Evidence |
| --- | --- |
| Discovery before search, with results, no results and stale building or room | `01`, `02`, `24`, `25`, `26`, `39` |
| Individual room selection, open period and resulting hold | `03`–`06` |
| Roster directory, create and edit, and explicit re-review after a changed signed roster | `07`–`09`, `38` |
| Group room review, mobile wrap, open period and initial zero holds | `10`–`13` |
| Administrator duplicate names, open controls, consent progress and left ticket | `14`–`17`, `34` |
| Holds, booking-period form, invitations, actual response and student drawer | `18`–`23`, `40`, `41` |
| Manager review, bound error, group proposal and confirmed reservations | `27`–`31` |
| Staff read-only review and student closed history | `32`, `33` |
| Script-blocked mobile native select, submitted hold and canonical ticket | `35`–`37` |

Browser checks exercised the open pickers with the keyboard, campus-qualified search and Enter, room selection and invitation response, Escape and drawer focus restoration. A scoped staff account received a 404 for the other building and had no approval link. The script-blocked preview used a test-only Content Security Policy. A real GET selected a room and a native `SELECT` supplied the booking period, a CSRF-protected POST created one hold and the ticket link opened the full page. The script-enabled browser reported no console errors for the checked booking and picker views.

The source comparisons preserve CampusDorm typography, canvas, navy emphasis and green availability styling. The room and summary rails keep approximately the reference split. Real fields and the group roster increase the height above the room cards. The hold table intentionally has fewer columns because the booking identity and deadline already appear in the ticket. The booking milestone introduces no visual assets. Review captures improved the initial building step by removing the redundant name field when the scoped picker is available, and corrected the invitation's radio styling after the mobile check.

## Verification

- The complete serial PostgreSQL regression passed 1,329 tests twice, with the second run finishing in 559.818 seconds. The final focused run after the last group navigation and radio changes passed 55 tests in 56.859 seconds. Two added cases cover aggregation across more than one room page, canonical building scope and queue filtering with snapshot counts.
- Django system checks, the migration dry run, JavaScript syntax checks and Git's whitespace check passed. The first local database attempt was blocked by the sandbox socket restriction. The isolated approved PostgreSQL runs connected successfully.
- On the synthetic preview, the aggregate for all displayed building cards used one read query. Reading room labels and their capacity annotations used one query, and reading the contextual bed labels for a booking's holds used one query. Counts exclude initial role, placement and pagination setup queries.
- The complete suite covers concurrency, deadline expiry and Automatic, Recommended and Manual allocation. Browser operations verified a real individual hold, a group request before and after final consent, a separate declined request with zero holds and Recommended group confirmation. Screen-reader and platform-level 200% zoom checks remain unverified. Individual Manual and Automatic browser workflows rely on the PostgreSQL coverage in this milestone.

## Carry-forward register

The private register and all D01–D42 remain active. This milestone adds evidence for the V7 booking surfaces only.

| ID | Carried-forward scope |
| --- | --- |
| VIS-01 | V9 floor-map bed inspection drawer and authorized detail navigation |
| VIS-02 | V9 floor and bed arrangement, compact tiles, legend and real record states |
| VIS-03 | V7 booking drawer verified open on desktop and mobile. Older credential receipt inspection remains V9. |
| VIS-04 | V7 administrator chooser distinguishes duplicate names by campus and number. Legacy choices remain V9. |
| VIS-05 | V7 room and hold rows retain location context. Legacy rows remain V9. |
| VIS-06 | V7 uses clear campus names and canonical building IDs. Legacy choices remain V9. |
| VIS-07 | V7 open and keyboard-operated controls and a native fallback were verified. Legacy adoption remains V9. |
| VIS-08 | V7 is compared above against five references. Older visual work remains V10. |

Full import replay, screen-reader coverage, 200% zoom, prior deployment and scheduling decisions, and older visual cleanup carry forward. Housing lifecycle refinement belongs to V8.
