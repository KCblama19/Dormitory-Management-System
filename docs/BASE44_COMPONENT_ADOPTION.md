# CampusDorm V2 component adoption

## V10 acceptance

| Component | Current treatment |
| --- | --- |
| Enhanced single-select and timezone picker | Both use the shared pale slate option highlight. The single-select retains contextual option text and a selection checkmark. The timezone control retains its own search and selected weight. Native widgets continue to submit Django's original values. |
| Bed and booking drawers | Both open from the right and keep their canonical detail links and authorized actions. |
| Public and workspace operation feedback | Enhanced feedback appears at bottom right. The last dismissal removes the stack. The native rendering remains in flow. |

[V10 route, reference and verification matrices](V10_FINAL_VISUAL_ACCEPTANCE.md)

## V7 adoption

| Shared component | V7 consumers |
| --- | --- |
| Page header, form fields, statuses and pagination | Discovery, room selection, roommate rosters, student bookings, building review queue and booking periods |
| Enhanced native single-select | Administrator building chooser, building and group selection, booking period and staff filters, and existing proposal fields |
| Booking mode links, step sections and review summary | Individual and group selection with Django GET and POST |
| Compact directory and contextual record labels | Student history, consent queue, holds in staff details and review forms |
| Left record drawer and canonical detail | Student and staff booking lists, with bound operations on dedicated forms |

[V7 reference comparison and verification](V7_BOOKING_ROOMMATE_DESIGN.md)

## V6 adoption

| Component | Consumers |
| --- | --- |
| Directory panel, status, field and pagination includes | Allocation requests and assignments. Scope-specific results and clear links retain the active tab. |
| Enhanced single-select | V6 directory filters, allocation preparation, manual mapping and revisions. The native field owns the submitted value and validation. Opt in with `data-enhanced-select`. Multiple selection and the existing timezone picker retain their own controls. |
| Record drawer and booking ticket | Staff booking queue, student booking list and authorized booking links on related allocation and assignment records. Standard detail links are the fallback. |
| Contextual housing labels | Building, campus, student and bed choices and V6 record displays. Existing model strings and primary keys remain authoritative. |

Legacy building, floor and other pre-V6 selects still use their established controls. The existing floor map and credential receipt remain in the deferred register.

## V4 adoption

| Shared component | V4 consumers |
| --- | --- |
| Joined directory toolbar and table | Students, staff, degrees, departments, majors, programs, academic years, enrollments, campus placements, and import history |
| Record form dialog, host, and existing workspace loader | Student and staff create/edit, student self-edit, and create/edit for all four catalogs and academic years |
| Save button | People and academic modal and standalone forms, and the existing university form dialog |
| Record action | Directory view and edit links. Edit links can open a dialog and retain their direct URL |
| Profile identity and section navigation | Student and staff administrative and self-service detail pages |
| Record summary and fact fields | Enrollment, campus placement, and profile detail. Existing lifecycle, history, and credential controls retain their dedicated partials |
| Workflow progress | Configure, Upload, Map, Review, Process, and Results share the existing vertical progress rail and compact narrow layout |
| Error feedback and secure receipt | Dialogs and standalone forms use existing inline errors. Student and staff provisioning use the same protected receipt renderer |

The table lists every repository template and its direct component usages. Parent layouts provide the page assets, shared button and control styles, operation feedback and the signed-in shell. Included templates have their own rows. The table records source adoption; see [visual system verification](BASE44_VISUAL_SYSTEM.md#v2-verification) for rendered evidence.

| Component | Shared definition |
| --- | --- |
| Tokens | `static/css/base.css` through `templates/base.html` |
| Header, Panel, Table | `static/css/components.css` page header, panel and responsive table styles |
| Filter | `static/css/components.css` filter bar and summary strip, `templates/includes/form_field.html` search variant, `templates/bookings/includes/tabs.html` linked queue variant |
| Metric, Status, Action | `static/css/components.css` and `templates/includes/metric.html`, `status.html`, `record_action.html` within the same includes directory |
| Form, Errors | `static/css/components.css`, `templates/includes/form_field.html`, `templates/includes/form_errors.html`, `static/js/form-feedback.js` |
| Timezone | `TimezoneSelect` in `apps/core/forms.py`, `apps/core/timezones.py`, `static/js/timezone-picker.js` and `static/css/components.css` |
| Dialog | Bootstrap and `static/css/components.css`, with `templates/includes/delete_confirmation.html` and the fetch lifecycle in `static/js/workspace.js` where used |
| Paging, Empty, Steps | `static/css/components.css`, `templates/includes/pagination.html`, `empty_state.html`, `workflow_progress.html` |
| Feedback | `templates/includes/messages.html`, `static/css/components.css`, `static/js/form-feedback.js`, both public and workspace layouts |

## V2 changes from the checkpoint

| Consumer | Before | V2 |
| --- | --- | --- |
| `templates/profiles/students/list.html` | Fixed-count pilot grid and custom native picker | Responsive shared filter bar, accessible compact labels and native select with the shared chevron |
| `templates/profiles/staff/list.html` | Bootstrap filter grid and hand-built metric panels | Shared filter bar and metric include. Role, building and staff/account labels stay visible for disambiguation |
| `templates/accommodation/directory.html`, `templates/university/list.html` | Bootstrap grid or earlier table toolbar | Shared toolbar. Each accommodation level keeps its own form fields and permissions |
| `templates/profiles/academic_catalog/departments/list.html`, `templates/profiles/academic_catalog/degrees/list.html`, `templates/profiles/academic_catalog/majors/list.html`, `templates/profiles/academic_catalog/programs/list.html` | Width-limited toolbar and text edit/delete actions | Flexible search and shared accessible edit/delete links. Lifecycle POST actions retain their explicit text |
| `templates/profiles/enrollments/list.html`, `templates/profiles/campus_assignments/list.html`, `templates/profiles/imports/history.html` | Separate Bootstrap filter layouts | Shared filter bar and original GET actions, status choices and result counts |
| `templates/assignments/assignment_list.html`, `templates/assignments/allocation_request_list.html`, `templates/bookings/includes/tabs.html` | Separate filter form grids and Bootstrap links | Shared toolbar for GET controls and connected summary links for booking sections |
| `templates/accounts/login.html`, `templates/accounts/claim_account.html`, `templates/landing_page.html` | Public-specific palette | CampusDorm identity and the same tokens, button, controls, validation and feedback as workspace |
| `templates/university/form.html`, `templates/university/form_dialog.html`, `templates/accommodation/form.html` | Native timezone select or separate search and select | Shared searchable picker and named native fallback |
| `templates/layouts/public.html`, `templates/layouts/workspace.html` | Public inline and workspace right-aligned feedback | Shared lower-left feedback, with in-flow rendering when scripts are disabled |

## Context-specific variants

- `templates/university/form_dialog.html` and `templates/university/delete_dialog.html` remain the enhanced same-page CRUD paths, with `templates/university/form.html` and `templates/includes/delete_confirmation.html` available as direct routes.
- `templates/profiles/academic_catalog/departments/form.html`, `templates/profiles/academic_catalog/majors/form.html`, `templates/profiles/academic_catalog/degrees/form.html`, `templates/profiles/academic_catalog/programs/form.html` and `templates/profiles/academic_year/form.html` retain their existing standalone POST and invalid-response navigation. The university dialog lifecycle is tied to its own fragment responses and fallback URL. These pages use the shared standalone form variant.
- `templates/accommodation/form.html`, `templates/assignments/allocation_prepare.html`, `templates/assignments/lifecycle_form.html`, `templates/profiles/students/provision.html`, `templates/profiles/staff/provision.html`, `templates/profiles/imports/map.html` and `templates/bookings/student/booking_form.html` preserve full-page workflows. GET steps for destination, candidate, inventory or file mapping selection use the form-section variant because their fields and guidance drive the next stage. Import upload, configuration and review follow the existing dedicated import workflow.
- `templates/profiles/students/includes/admission_modal.html`, `templates/profiles/students/includes/eligibility_modal.html`, `templates/profiles/students/includes/account_status_modal.html`, `templates/profiles/staff/includes/responsibility_modal.html` and `templates/profiles/staff/includes/status_modal.html` inherit the shared Bootstrap dialog surface and controls. Their confirmation content, action dispatch, and follow-up pages retain the existing behavior.
- Django admin uses the framework's own layouts. CampusDorm account views use the public layout.
- Native single-select menus use the browser/OS popup. Multi-select, calendar and checkbox/radio widgets retain their intrinsic behavior. Forced-colors mode restores the platform arrow. Wide data tables keep localized scrolling. Inline mentions of status inside a sentence or timeline remain text for readability.

## Template inventory

| Template under `templates/` | Direct shared components |
| --- | --- |
| `accommodation/detail.html` | Header, Panel, Table, Status, Dialog, Paging |
| `accommodation/directory.html` | Header, Panel, Filter, Table, Form, Paging |
| `accommodation/form.html` | Header, Panel, Form, Errors, Timezone |
| `accommodation/records_table.html` | Table, Status, Empty |
| `accommodation/status.html` | Status |
| `accounts/claim_account.html` | Panel, Form, Errors, Steps |
| `accounts/dashboard/admin_metrics.html` | Metric |
| `accounts/dashboard/assignment_work.html` | Panel, Metric |
| `accounts/dashboard/bed_inventory.html` | Panel, Metric |
| `accounts/dashboard/booking_queues.html` | Panel, Metric |
| `accounts/dashboard/operations.html` | Panel, Status |
| `accounts/dashboard/student.html` | Panel |
| `accounts/dashboard/student_bookings.html` | Panel |
| `accounts/dashboard.html` | Header, Panel |
| `accounts/login.html` | Panel, Form, Errors |
| `assignments/allocation_action.html` | Header, Panel, Form, Errors |
| `assignments/allocation_prepare.html` | Header, Panel, Form, Errors |
| `assignments/allocation_request_detail.html` | Header, Panel, Table |
| `assignments/allocation_request_list.html` | Header, Panel, Filter, Table, Status, Form, Paging |
| `assignments/assignment_detail.html` | Header, Panel |
| `assignments/assignment_list.html` | Header, Panel, Filter, Table, Status, Form, Paging |
| `assignments/lifecycle_form.html` | Header, Panel, Form, Errors |
| `assignments/lifecycle_history.html` | Panel |
| `assignments/manual_row.html` | Form |
| `base.html` | Global layout |
| `bookings/includes/detail.html` | Panel, Table |
| `bookings/includes/operation_form.html` | Panel, Form, Errors |
| `bookings/includes/status.html` | Status |
| `bookings/includes/tabs.html` | Metric |
| `bookings/staff/booking_decision.html` | Header, Panel |
| `bookings/staff/booking_detail.html` | Header, Panel, Status |
| `bookings/staff/booking_period_form.html` | Header |
| `bookings/staff/booking_period_list.html` | Header, Panel, Table, Paging, Empty |
| `bookings/staff/booking_queue.html` | Header, Panel, Filter, Table, Status, Paging, Empty |
| `bookings/staff/building_list.html` | Header, Panel, Paging |
| `bookings/student/booking_detail.html` | Header, Status |
| `bookings/student/booking_form.html` | Header, Panel, Table, Form, Errors, Paging, Empty |
| `bookings/student/booking_invitation.html` | Header |
| `bookings/student/booking_list.html` | Header, Panel, Filter, Table, Status, Paging, Empty |
| `bookings/student/booking_withdraw.html` | Header |
| `bookings/student/roommate_group_form.html` | Header, Panel, Form, Errors |
| `bookings/student/roommate_group_list.html` | Header, Panel, Table, Action, Paging, Empty |
| `includes/breadcrumbs.html` | Content or structural partial |
| `includes/delete_confirmation.html` | Header, Panel |
| `includes/detail_field.html` | Content or structural partial |
| `includes/empty_state.html` | Empty |
| `includes/form_errors.html` | Errors |
| `includes/form_field.html` | Form |
| `includes/history_pagination.html` | Paging |
| `includes/messages.html` | Feedback |
| `includes/metric.html` | Metric |
| `includes/pagination.html` | Paging |
| `includes/record_action.html` | Action |
| `includes/sidebar.html` | Content or structural partial |
| `includes/status.html` | Status |
| `includes/workflow_progress.html` | Steps |
| `includes/workspace_date.html` | Content or structural partial |
| `landing_page.html` | Content or structural partial |
| `layouts/public.html` | Feedback, Global layout |
| `layouts/workspace.html` | Form, Feedback, Global layout |
| `profiles/academic_catalog/degrees/form.html` | Header, Panel, Form, Errors |
| `profiles/academic_catalog/degrees/list.html` | Header, Panel, Filter, Table, Status, Action, Form, Paging, Empty |
| `profiles/academic_catalog/departments/form.html` | Header, Panel, Form, Errors |
| `profiles/academic_catalog/departments/list.html` | Header, Panel, Filter, Table, Status, Action, Form, Paging, Empty |
| `profiles/academic_catalog/form.html` | Content or structural partial |
| `profiles/academic_catalog/majors/form.html` | Header, Panel, Form, Errors |
| `profiles/academic_catalog/majors/list.html` | Header, Panel, Filter, Table, Status, Action, Form, Paging, Empty |
| `profiles/academic_catalog/programs/form.html` | Header, Panel, Form, Errors |
| `profiles/academic_catalog/programs/list.html` | Header, Panel, Filter, Table, Status, Action, Form, Paging, Empty |
| `profiles/academic_year/form.html` | Header, Panel, Form, Errors |
| `profiles/academic_year/list.html` | Header, Panel, Table, Status, Empty |
| `profiles/campus_assignments/arrival.html` | Header, Panel, Status, Form, Errors |
| `profiles/campus_assignments/create.html` | Header, Panel, Form, Errors |
| `profiles/campus_assignments/detail.html` | Header, Panel, Status |
| `profiles/campus_assignments/end.html` | Header, Panel, Status, Form, Errors |
| `profiles/campus_assignments/list.html` | Header, Panel, Filter, Table, Status, Action, Form, Errors, Paging, Empty |
| `profiles/campus_assignments/transfer.html` | Header, Panel, Status, Form, Errors |
| `profiles/enrollments/create.html` | Header, Panel, Form, Errors |
| `profiles/enrollments/detail.html` | Header, Panel, Status |
| `profiles/enrollments/includes/lifecycle_management.html` | Panel, Status, Form, Dialog |
| `profiles/enrollments/includes/primary_management.html` | Panel, Dialog |
| `profiles/enrollments/list.html` | Header, Panel, Filter, Table, Status, Action, Form, Errors, Paging, Empty |
| `profiles/enrollments/update.html` | Header, Panel, Form, Errors |
| `profiles/imports/base.html` | Header, Steps |
| `profiles/imports/configure.html` | Panel, Form |
| `profiles/imports/detail.html` | Panel, Form, Dialog |
| `profiles/imports/history.html` | Panel, Filter, Table, Status, Form, Paging |
| `profiles/imports/map.html` | Panel, Form |
| `profiles/imports/rows.html` | Panel, Table, Status, Paging |
| `profiles/imports/upload.html` | Panel, Form |
| `profiles/provisioning/includes/credential_management.html` | Content or structural partial |
| `profiles/provisioning/includes/credential_reissue_modal.html` | Dialog |
| `profiles/provisioning/receipt.html` | Panel, Form |
| `profiles/staff/detail.html` | Panel |
| `profiles/staff/edit.html` | Header, Panel, Form, Errors |
| `profiles/staff/includes/account_information.html` | Panel |
| `profiles/staff/includes/building_responsibility.html` | Panel |
| `profiles/staff/includes/contact_information.html` | Panel |
| `profiles/staff/includes/delete_modal.html` | Form, Dialog |
| `profiles/staff/includes/identity_removal.html` | Panel, Action |
| `profiles/staff/includes/personal_information.html` | Panel |
| `profiles/staff/includes/profile_header.html` | Panel, Status, Action |
| `profiles/staff/includes/responsibility_modal.html` | Form, Dialog |
| `profiles/staff/includes/responsibility_modals.html` | Content or structural partial |
| `profiles/staff/includes/status_fields.html` | Status |
| `profiles/staff/includes/status_management.html` | Content or structural partial |
| `profiles/staff/includes/status_modal.html` | Table, Dialog |
| `profiles/staff/list.html` | Header, Panel, Metric, Filter, Table, Status, Action, Form, Errors, Paging, Empty |
| `profiles/staff/provision.html` | Header, Panel, Form, Errors |
| `profiles/students/admission_confirmation.html` | Header, Panel |
| `profiles/students/detail.html` | Panel |
| `profiles/students/edit.html` | Header, Panel, Form, Errors |
| `profiles/students/includes/account_information.html` | Panel |
| `profiles/students/includes/account_management.html` | Panel, Status |
| `profiles/students/includes/account_status_modal.html` | Dialog |
| `profiles/students/includes/admission_management.html` | Panel, Status |
| `profiles/students/includes/admission_modal.html` | Dialog |
| `profiles/students/includes/campus_history.html` | Panel, Table, Status, Action, Empty |
| `profiles/students/includes/campus_status.html` | Status |
| `profiles/students/includes/contact_information.html` | Panel |
| `profiles/students/includes/current_campus.html` | Panel, Status, Action, Empty |
| `profiles/students/includes/current_enrollment.html` | Panel, Status, Action, Empty |
| `profiles/students/includes/delete_modal.html` | Form, Dialog |
| `profiles/students/includes/eligibility_management.html` | Panel, Status, Action |
| `profiles/students/includes/eligibility_modal.html` | Status, Form, Dialog |
| `profiles/students/includes/enrollment_history.html` | Panel, Table, Status, Action, Empty |
| `profiles/students/includes/enrollment_status.html` | Status |
| `profiles/students/includes/identity_removal.html` | Panel, Action |
| `profiles/students/includes/lifecycle_management.html` | Content or structural partial |
| `profiles/students/includes/lifecycle_modals.html` | Content or structural partial |
| `profiles/students/includes/personal_information.html` | Panel |
| `profiles/students/includes/profile_header.html` | Panel, Status, Action |
| `profiles/students/includes/profile_readiness.html` | Panel, Status |
| `profiles/students/includes/status_fields.html` | Status |
| `profiles/students/list.html` | Header, Panel, Metric, Filter, Table, Status, Action, Form, Errors, Paging, Empty |
| `profiles/students/provision.html` | Header, Panel, Form, Errors |
| `university/delete_dialog.html` | Dialog |
| `university/form.html` | Header, Panel |
| `university/form_dialog.html` | Dialog |
| `university/form_fields.html` | Form, Errors, Timezone |
| `university/list.html` | Header, Panel, Filter, Table, Status, Action, Form, Empty |

## V3 dashboard adoption

All four roles compose the existing shared metric, panel, button, status and navigation styles. `capacity_metrics.html` serves administrator and manager. `inventory_metrics.html` also serves the staff inventory panel. `queue_rows.html` and `utilization.html` serve role-appropriate work lists and labelled occupancy values. Dashboard grid and row layout lives in `workspace.css`. The [role dashboard design record](V3_DASHBOARD_DESIGN.md) documents scope and coverage.

## V5 accommodation adoption

| Shared component | V5 consumers |
| --- | --- |
| Directory panel, filter, count and page controls | Campus, building, floor, room, bed and bed configuration directories |
| Record action, linked identity and contextual breadcrumbs | Accommodation directories and detail pages |
| Workspace form dialog, host, inline errors and Save | Campus, building and floor create/edit, room create, bed create/position, and configuration create/edit |
| Timezone picker, campus geography and native form fields | Campus modal and standalone form |
| Fact fields, panels and status badges | Accommodation detail pages, room and bed inventory, setup and review |
| Paginated related inventory | Campus buildings, building floors, floor room overview/table, and room beds |
| Dedicated workflow form with shared feedback | Building setup, floor room generation, room impact review and protected operations |

University keeps its existing directory, campus link and protected operation components. The previous template inventory describes adoption at the earlier checkpoint. See [route and verification coverage](V5_ACCOMMODATION_DESIGN.md).
## V8 housing lifecycle adoption

| Shared component | V8 consumers |
| --- | --- |
| Workspace shell, breadcrumbs, directory toolbar, table, count and pagination | Assignment directory, existing lifecycle work views and student history |
| Status badges, record fact fields and panels | Student residence, canonical reservation and assignment tickets, transfer comparison and request history |
| Enhanced single select, form fields, errors and messages | Directory filters, destination filter and picker, decision and physical confirmation fields |
| Scoped record links and V6 left booking drawer | Assignment ticket links to booking origin, allocation, profile, bed and transfer records according to their existing scope |

The location include serves both sides of transfer comparisons, directory rows and assignment tickets. Arrival facts and warnings are shared between the student residence, assignment detail and operation summary where applicable. The [V8 design record](V8_HOUSING_LIFECYCLE_DESIGN.md) tracks coverage and carry-forward work.

## V9 adoption

| Primitive | Consumers | Variants and verification |
| --- | --- | --- |
| Typed record drawer | Floor detail inventory, student booking list, staff booking queue, allocation request detail and assignment detail | Bed and booking both dock on the right. Each uses its own authorized fragment and canonical link. |
| Workspace enhanced single-select | Accommodation directories and forms, staff/student forms and filters, academic catalog and placement forms, import configuration and mapping, room generation and building setup, allocation filters and formsets, booking and housing lifecycle forms | Applies to labeled standalone single-selects in the workspace, including inserted form controls. The timezone picker, multiple selections, list-sized selects, wrapping or absent labels and unsupported browsers retain their own controls. Django admin is outside the workspace. |
| Housing choice labels | Accommodation directory parent filters and scoped hierarchy forms, staff directory/provisioning/transfer picks, import creation defaults | Labels come from the field’s queryset. Campus choices can add university code when needed. Existing academic placement date workflows retain timezone and campus-code context in their choices. |
| Directory controls and feedback | Accommodation directories use the shared compact filter, table, count and pagination patterns. Workspace and public layouts use the shared operation feedback and field-error includes. | The feedback stack floats on the right with scripting and renders in flow without it. |
| Credential receipt | Student/staff provisioning and reissue, bulk import batch detail | Individual delivery remains standalone. The bulk screen uses its existing re-authenticated download. |
| Local favicon | Shared base template | The static PNG is included in workspace, public and receipt shells. |
