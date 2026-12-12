# CampusDorm visual system

## V10 acceptance styling

Enhanced option lists use a white surface, navy text and the pale slate highlight `#eef2f6` sampled from the open-select reference. Selection retains its checkmark in the shared combobox. Keyboard navigation retains a distinct outline, including when the active row is also selected. The dedicated timezone list uses the same highlight and preserves its own search. Form focus and primary actions retain the CampusDorm green.

Both record drawers open from the right. Floating operation messages appear at bottom right and render in document flow when scripting is unavailable. See [V10 acceptance evidence](V10_FINAL_VISUAL_ACCEPTANCE.md).

## V7 accommodation discovery and bookings

Discovery uses a dated search and a three-track building grid. Navy top borders, green availability badges and paired metric wells distinguish each card. Counts cover compatible rooms across the eligible building results. The card action preserves the planned date and exact building ID.

Booking uses a numbered selection rail and a right-side summary on desktop. The summary follows the viewport when its full height fits. On small screens it follows the room list, and room links jump to it. A navy outline and a text label identify the selected room. Anonymous capacity tiles express counts, and the booking service determines the exact beds.

Booking queues use the shared tabs, filter toolbar and table. Group consent comes from the submitted participant snapshot. Temporary holds use contextual bed labels and recorded acquisition and closure times in the existing booking ticket. The booking status and linked assignment communicate the actual outcome. [V7 design and verification](V7_BOOKING_ROOMMATE_DESIGN.md)

## V6 allocation, assignment and booking tickets

Housing directories group the search, filters, table and result count into one surface. Record identity combines a readable primary label with campus and building context. Status pills carry the actual lifecycle label. Queue and Current have independent meanings, while History includes all scoped records.

The shared single-select uses an anchored option list with search where useful. The booking ticket uses a dimmed workspace, a fixed heading, scrollable facts and an action footer. See [V6 coverage and evidence](V6_ALLOCATION_ASSIGNMENT_DESIGN.md).

## V4 People and academic records

Use one directory surface for the filter toolbar, table, result count, and paging. Lead with the person's name and show the institutional ID and registered email when available. Keep operational states separate and display their source labels. A filtered empty directory retains the columns and offers Reset.

Use **Add**, **Edit**, and **Save** with the shared plus, pencil, and save icons when the page or dialog supplies the object. Give repeated row actions an accessible name that includes the record. Keep explicit verbs for lifecycle operations, credential delivery, and import confirmation.

Ordinary People and catalog forms share their field partials between standalone pages and Bootstrap dialogs. Wide dialogs use three student columns or two staff columns, then reflow to a single mobile column. The form body scrolls independently of the title and footer. Present institutional facts in a read-only disclosure below the editable fields. A server rejection reopens the bound form with field errors in its originating workspace. Provisioning submits directly to its existing protected receipt.

Profiles use a shared identity header and a compact section index beside the details on desktop. Narrow views keep those same anchor links in a wrapping row. Academic and campus records use the shared facts and history panels. Bulk import retains the six-stage desktop progress rail and uses a compact current-step card on narrow screens. See the [V4 implementation report](V4_PEOPLE_ACADEMIC_DESIGN.md).

V1 applies to the authenticated workspace. The reference is the twelve-image CampusDorm package. The implementation uses the Phase 12 Django views, policies, forms and services for live data and actions.

## Shared styles

| Element | V1 treatment |
| --- | --- |
| Canvas, panels and borders | Cool `#f7f9fb` canvas, white panels, `#e2e8f0` borders, 8 px panel radius |
| Text and actions | Navy `#0f172a` foreground and slate `#586a80` supporting text. Green `#166534` primary and active navigation |
| Typography | Inter or the installed system sans-serif. 28 px page headings, 14 px controls and table body, 11–12 px compact labels |
| Workspace | 56 px sticky topbar, 31 px breadcrumb row, 24 px desktop content inset, 240 px expanded sidebar and 72 px icon rail |
| Narrow layouts | Below Bootstrap's 992 px breakpoint, navigation is a focus-trapped drawer with an independent scroll area. It occupies up to 84% of the viewport, capped at 384 px. At small widths content uses a 14 px gutter and metrics use two columns |
| Form controls | Django bound fields and Bootstrap controls. Browsers supporting customizable native selects receive the bordered picker on desktop. Other browsers use their native picker |
| Feedback | Server messages appear in a dismissible lower-right stack. Field and form errors remain attached to the form |

Apply the workspace tokens in `static/css/workspace.css` to later milestones. Use the shared page header, metric, panel, status, table, form-field and breadcrumb patterns for new authenticated screens. Keep navigation permission-derived. The browser jump reads the same rendered sidebar links and filters them locally.

## Dialogs and timezones

University create and edit supply a representative Bootstrap modal. The modal loads the server form, submits to its regular Django endpoint and reopens on rejection with bound fields and validation messages. Direct links still serve full-page forms. The delete dialog checks the same university state as the standalone confirmation and posts with CSRF. The service decides the result at submission time.

Selectors keep canonical IANA values and show a current compact offset before the location, such as `UTC+5:45 — Kathmandu (Asia)`. Campus suggestions reuse labels from the option list and accept searches by offset, place or IANA key. The workspace indicator follows the page campus, staff building or student's current campus, then the project default. Actual timestamps use the offset at the recorded instant where an offset is printed. Database values and campus-local deadline calculations use the existing zone identifiers.

## Reference comparison

The originals stay in the supplied private package. Browser captures use fictional data in a separate local PostgreSQL database. The baseline captures cover the administrator overview and student directory at 1440×900, and the overview and open drawer at 390×844. V1 captures use Chromium at 100% zoom. The larger source detail captures appear scaled relative to CSS pixels. Compare shell proportions and stable edges with the full-page originals before comparing density and component shape with the detail originals.

At a 1280 px browser viewport, the expanded application's content starts at x264 and its first KPI row at y216. The first row is 126 px tall. In the comparable expanded original, those values are approximately x261, y215 and 127 px. The second row starts at y354 compared with approximately y353 in the original. The operational panels begin at y444 compared with approximately y433 because the Django availability label wraps. Full-page comparison captures are `V1-admin-expanded-full-1440.png` and `V1-admin-full-390.png`. The lower drawer comparison is also available at 900 px in `V1-lower-drawer-900x900.png`.

| Original | Rendered evidence | Remaining difference |
| --- | --- | --- |
| 01 | `V1-01-admin-collapsed-1440x900.png` | Django destination inventory and Bootstrap icon silhouettes differ. Real queues replace prototype floor map, charts, activity and desk schedule. |
| 02 | `V1-02-admin-expanded-1440x900.png` | Reference five-card rows and split panels use Django labels and counts. Panels and full-page height differ because the reference has additional modules and longer sample lists. |
| 03 | `V1-03-account-menu-1440x900.png` | Workspace offset is added beside language. Notifications are marked unavailable. Menu content uses the signed-in account, authorized profile link when applicable, and POST sign-out. |
| 04 | `V1-04-students-filter-open-1440x900.png` | Directory preserves four status filters, apply and reset, bulk import, student provisioning, and the existing profile action. The filter picker uses native selection behavior. |
| 05 | `V1-05-university-create-1440x900.png` | The representative university form has four fields. Its height follows the real form and its footer stays reachable. Student provisioning keeps its separate workflow. |
| 06 | `V1-06-university-select-open-1440x900.png` | The timezone picker has more options, includes compact offsets, and chooses its opening direction based on viewport space. |
| 07 | `V1-07-university-edit-1440x900.png` | University fields and help text replace prototype student fields. |
| 08 | `V1-08-university-delete-1440x900.png` | Confirmation describes the actual university campus dependency. |
| 09 | `V1-09-protected-delete-toast-1440x900.png` | Browser captured a university activated after opening its delete dialog. The alert shows this real protection error. The directory retains campus links, website and lifecycle actions. |
| 10 | `V1-10-admin-390x844.png` | The heading can wrap, breadcrumbs stay available, and omitted prototypes shorten the overview. |
| 11 | `V1-11-drawer-open-390x844.png` | The drawer includes the current role footer, real destinations and the disabled language display. |
| 12 | `V1-12-drawer-lower-groups-390x844.png` | Lower groups reflect authorized Django accommodation and academic routes. Reports, audit and system configuration are deferred. |

Remaining visual differences also include the installed font fallback, native/Bootstrap focus treatment, and scrollbars on the capture platform. Final visual approval belongs to the project owner. Authentication, detailed role dashboards, later module redesigns, language switching, notifications, system audit and system configuration are outside V1.

## Coverage at the V1 checkpoint

| Area | Evidence |
| --- | --- |
| Workspace | Browser capture at 1440×900, 1280×900, 390×844 and 375×844. Verified saved rail preference, jump search by keyboard, account menu Escape, CSRF sign-out form, drawer Escape and focus restoration, and localized table scroll. |
| Overview and student directory | Twelve reference states compared. PostgreSQL dashboard and navigation tests cover role-specific links and limited workspaces. Student directory tests cover filter results and retained summary counts. |
| Forms and delete | Browser verified opened selects, create and edit, bound inputs after server rejection, corrected create with success feedback, and protected delete with persistent error. Django integration tests cover the standalone URL, access denial, canonical timezone persistence, and stale delete confirmation. |
| Calendar presentation | Regression tests cover seasonal DST, fractional and historical offsets, page/building/student scope, IANA values and campus-local booking and arrival behavior. |

## V2 application-wide rules

Shared components ship through their normal template and asset entry points. A shared change includes all affected consumers in the same milestone. Later milestones can change a page's composition, hierarchy or specialized workflow. See the [component adoption matrix](BASE44_COMPONENT_ADOPTION.md) for the checkpoint comparison, template inventory and rationale for workflow variants.

- Define CampusDorm colors, typography, sizing and elevation in `static/css/base.css`. Define controls, buttons, tables, panels, status, feedback and filter treatments in `static/css/components.css`. The shared styles load after Bootstrap and before layout CSS. The public and workspace layouts use the same component assets.
- Directory toolbars wrap based on available width. Search gets the flexible space and spans the row on narrow screens. Standard filter inputs, native single selects and buttons are 38 CSS px at desktop and 44 CSS px below 768 px. Controls have an 8 px radius, fine borders, a 15 px slate chevron and a restrained shadow. Student filters use screen-reader labels and concise defaults. Filters with potentially ambiguous selected values keep visible labels.
- Single-selects retain native popup and keyboard behavior with a shared SVG for the closed field. Forced colors restores the platform indicator. Date inputs, checkboxes, radios and multi-selects keep their native affordances. The reference crops are scaled images. Django retains its four student filters, the Apply action and the conditional Reset action.
- Both timezone fields use `TimezoneSelect` and the same progressively enhanced picker. It searches normalized IANA identifiers, location and country labels, campus-local GeoNames aliases already supplied by the location service and exact numeric offsets. Beijing is an explicit Shanghai search alias. Country labels use the installed IANA country table and django-countries. The picker gives current and campus-relevant zones priority on open. Selecting a result changes the original named select. The separate location suggestion still requires explicit acceptance. Offsets in the option labels are current at render time. Existing instant-specific offsets and deadline calculations retain the original IANA values.
- Authentication retains the existing landing page, centered sign-in form, and three server-controlled activation stages. Bound Django field groups keep labels, help, error IDs and ARIA descriptions. Form feedback focuses a visible error or a linked summary when a long form has several errors. The shared message renderer positions operation notices in the lower-left safe area. Success and information expire after six seconds of unpaused reading time. Warnings and errors remain dismissible. Messages render in normal document flow when scripts are unavailable.

## V2 verification

V2 started at `2a3b109dc912afcdf0b5fe652ec90a236e186125`. The working frontend design specification in this checkout is `docs/FRONTEND_DESIGN.md`. V2 supersedes the V1 control and feedback treatment above. The lower-left message location is the requested departure from the V1 capture. Popup chrome for ordinary selects follows the browser and operating system.

The rendered evidence uses a loopback-only PostgreSQL 18 database and fictional identities. The preview browser served the project's existing, version-pinned Bootstrap and Bootstrap Icons assets from a temporary mirror cache because the configured CDN connection reset on this host. Application asset URLs and versions follow the checkout. Browser screenshots are stored outside the repository.

| Check | Result |
| --- | --- |
| PostgreSQL regression | 1,316 passed, including concurrent operations, timezone and campus deadline tests |
| Focused PostgreSQL | 175 passed for accounts, core components, university, accommodation, booking and assignment. A further 164 passed for profile directories and institutional claim views |
| Project checks | Django system check and migration dry run passed. No schema changes detected. Git whitespace and JavaScript syntax checks passed |
| Directory filters | Chrome rendered the student bar at 1,636 CSS px and at 1440, 1280, 390 and 375 px viewport widths. Desktop search, all four selects and Apply aligned at 38 px. The reference treatment is applied to the broader search and control groups with the Django field set. Browser checks covered Apply, an empty result and Reset |
| Shared components | Desktop and mobile captures cover staff, university, campuses, buildings, rooms, departments, enrollment, campus placement, allocation requests, assignments, booking queues, import history and the staff responsibility dialog. Chrome exercised administrator, building staff, building manager and student routes. Edge verified the shared chevron, timezone picker and forced-color select fallback |
| Timezone picker | Chrome exercised university modal opening and reopening, keyboard selection and Escape, save and optional clear, campus selection, an explicit Beijing suggestion and preservation after a country change. It verified China, Shanghai, Beijing, IANA and positive, fractional, negative and zero offsets. The native field remained keyboard-selectable with page JavaScript disabled |
| Authentication and feedback | Chrome exercised invalid sign-in, the three successful activation stages, password mismatch and secret clearing, success redirect, logout, long-form campus errors and protected university deletion. It verified lower-left placement, dismissal, and success expiry after releasing focus |

Headless screenshots show the native closed field and focus. The operating system's open select menu is outside the page capture. Timezone searches cover the IANA city and country data plus the locality aliases described above. Individual campus geography queries provide aliases for the selected region. Long names remain fully available in the native menu when a closed control has limited width.

## V3 role dashboards

Dashboard composition follows available workspace width. Wide layouts use a broad panel beside a narrower action or work column. Smaller layouts stack the panels in reading order. Student and staff summary rows use four columns at wide widths and a two-column grid on phones. Operational dashboards share labelled queue rows, panel headers and text-labelled occupancy ratios. Independent inventory counts retain their own labels because their definitions can overlap.

The student dashboard uses one primary action, a current accommodation panel, four metrics and a next-steps panel. Administrator, manager and staff compositions adapt the same components to institutional capacity, management decisions and desk work. See [role dashboard design and verification](V3_DASHBOARD_DESIGN.md).

## V5 accommodation hierarchy

The joined directory and ordinary form dialog extend to accommodation. Record details group overview, configuration and operational facts with authorized actions and parent or child links. Floor detail adds responsive room cards with text-labelled bed states and preserves the paginated room table. Campus forms in either presentation use the same geography and native IANA timezone controls. Dedicated inventory workflows show inheritance, limits, estimates and signed impact. See the [V5 accommodation design and evidence](V5_ACCOMMODATION_DESIGN.md).
## V8 housing lifecycle

My accommodation leads with the occupied residence or arrival schedule. The full-page assignment ticket gives room and bed the strongest emphasis, with role-scoped actions and open requests nearby. The same heading, location, fact fields and status badges carry into decision forms. Transfer forms place the source stay and destination side by side on desktop and stack them in that order on mobile. The transfer queue uses the existing assignment work filter and the compact directory table treatment.

Consequences appear before the form controls. Cancellation and termination use destructive emphasis on the final submission. Physical confirmations begin with an empty selection. Read [the V8 design record](V8_HOUSING_LIFECYCLE_DESIGN.md).

## V9 consolidated refinement

- Floor detail leads with the paginated room inventory and retains the room table. Bed position, a status glyph and the matching legend encode the tile state. Counts distinguish configured, physical and uncommitted positions. The inspection panel lists condition, reservation, occupancy, booking hold and floor restriction independently.
- Bed and booking record drawers share one modal. Both open on the right per the owner’s final direction. The canonical links also work without scripting. The right-aligned floating feedback stack uses the safe area. Form validation and unenhanced feedback remain in document flow.
- The workspace progressively enhances labeled single-selects. The open menu uses the shared surface, focus and status treatments, with contextual lines for housing options. Native controls own validation and submitted values. Timezones retain their separate search and suggestion behavior.
- The protected credential receipt presents account identity, temporary credentials, private delivery instructions and activation steps. The bulk receipt uses the same warning treatment on its existing authenticated download form. A local CampusDorm favicon is shared through the base template.

See the [V9 implementation and verification record](V9_CONSOLIDATED_REFINEMENT.md).
