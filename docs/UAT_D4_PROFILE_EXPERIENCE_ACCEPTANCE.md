# UAT-D4 profile experience

UAT-D4 follows accommodation inventory checkpoint `c8c078a78cce7c03f515ae4594d87170cfc5aaf3`. Owner visual acceptance is pending.

The student profile distinguishes campus placement, building designation and current accommodation. Assign campus is available when there is no effective campus placement. Building designation is separate from the named room and bed, and scheduled designations are visible with their start dates. Institutional history remains available. A transfer action opens the existing coordinated housing workflow from the current stay.

The accommodation section offers the relevant record and existing workflow links for a reservation, current stay, pending transfer, checkout or new accommodation. Global administrators can preselect a qualified student in the existing allocation form. The building, date and roster are validated by the scoped allocation choices. A student can open booking discovery for compatible inventory within their designated building. The app revalidates actual decisions in the existing services.

Readiness shows outstanding administrative issues with authorized review links. A ready profile omits the panel and its navigation item. Optional academic information remains independent of readiness. The initial building designation reason is editable and defaults to “Initial building designation.” The designation form requires input for subsequent changes and termination. Student and staff navigation centers through tablet widths and retains the desktop side rail at the existing Bootstrap extra-large breakpoint.

## Changed files

- Profile view and action selection in `apps/profiles/views/student/student_views.py` and `apps/profiles/views/student/accommodation.py`.
- Building designation and provisioning in `apps/profiles/views/student/building_placement.py`, `apps/profiles/student/forms/student_profile_forms.py`, `templates/profiles/students/building_placements.html` and `templates/profiles/students/provision_fields.html`.
- Shared assignment entry checks and allocation preselection in `apps/assignments/lifecycle.py`, `apps/assignments/views/views.py`, `apps/assignments/views/allocation_views.py` and `templates/assignments/allocation_prepare.html`.
- Student overview links in `apps/accounts/dashboard.py` and `templates/accounts/dashboard/student.html`.
- Profile rendering in `templates/profiles/students/detail.html`, `templates/profiles/students/includes/accommodation.html`, `templates/profiles/students/includes/current_campus.html`, `templates/profiles/students/includes/profile_readiness.html`, `templates/profiles/staff/detail.html` and `static/css/components.css`.
- Regression cases in `apps/assignments/tests.py`, `apps/profiles/tests/test_building_placement.py` and `apps/profiles/tests/test_student_detail.py`.

## Verification

- The profile reuses effective institutional relationships, limits the current housing read to one scoped assignment and resolves only its open lifecycle records. Allocation preselection uses the existing bounded, dated candidate roster. Student booking entry uses the existing dated room discovery selector.
- The local focused PostgreSQL suite passed all 313 tests. Seven follow-up tests passed after correcting the transfer cancellation link. The follow-up includes both profile lifecycle cases and the production settings checks that reported errors in the aborted parallel run.
- The first full run stopped after finding a transfer URL name mismatch. The corrected full regression passed all 1,449 tests in 226.101 seconds, including the existing migration and rollback coverage. It used disposable local PostgreSQL with two separate worker databases and a process-local MD5 test password hasher. Django system, migration drift and Git whitespace checks passed.
- Chrome verified student and staff profiles at 1440, 1024, 768, 390 and 320 CSS pixels. It checked the centered staff navigation at both tablet widths, current and historical housing states, protected profile access, role-appropriate actions, booking discovery, allocation preselection and editable designation defaults. The integrated browser run also checked directory metrics and scoped filters, campus creation and parent continuation, floor inventory and bed drawer behavior.
- The 22 captures are under `uat-d2-local/browser-d4-e89ae452/screenshots` in the task visualization directory. Before images use the D3 templates and CSS with the current local backend and the same fictional data. Verification covered semantics and keyboard interaction in Chrome. Screen-reader and automated accessibility scans remain pending.
- This report is included in the local checkpoint `Complete UAT-D4 profile experience`.
- The schema and dependency files remain unchanged. The historical account activation incident remains open.
