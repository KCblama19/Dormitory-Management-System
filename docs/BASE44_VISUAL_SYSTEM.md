# CampusDorm visual system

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
