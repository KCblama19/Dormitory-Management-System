# Accommodation architecture alignment inventory

## A0 checkpoint

Local main and feature/accommodation-architecture-alignment both resolve to 08c227b9daaff9d3fb352e3e6d043fcb46fcfde6. No tracked differences at baseline. Django system check passed. Model drift check reported no changes. The baseline lifecycle replay and PostgreSQL regression count remain pending.

## Migration and authority decisions

| Operation | Required behavior |
| --- | --- |
| Administrative selection | Staff, managers and global administrators may select any of the three methods within existing scope. Building configuration does not control choice. |
| Automatic execution | Preserve ordinary staff execution for system-selected beds. |
| Human selection | Preserve existing final approval authority. Staff proposals are nonbinding. Authorized final reviewers can complete the operation directly. |
| Booking approval | One authorized decision consumes the exact holds and creates reservations atomically after required consent. |
| Existing requests | Preserve saved method, exact proposals, state and provenance. Require explicit reconciliation for ambiguous records. |
| Placement | Global administrators authorize effective campus and building. Campus membership alone confers no building authorization. |

## Baseline dependency index

Paths are literal source matches, including historical migrations and regression coverage. Indirect callers still require inspection.

### academic_year__is_current

- `apps/assignments/selectors.py`
- `apps/assignments/services/transfer_service.py`
- `apps/profiles/student/models/managers/studentQuerySet.py`
- `apps/profiles/student/models/student_models.py`

### current_enrollment

- `apps/profiles/student/models/student_models.py`
- `apps/profiles/tests/test_catalog_concurrency.py`
- `apps/profiles/tests/test_enrollment_concurrency.py`
- `apps/profiles/tests/test_enrollment_corrections.py`
- `apps/profiles/tests/test_enrollment_creation.py`
- `apps/profiles/tests/test_enrollment_directory.py`
- `apps/profiles/tests/test_profile_import_academic_updates.py`
- `apps/profiles/tests/test_student_assignment_integration.py`
- `apps/profiles/tests/test_student_concurrency.py`
- `apps/profiles/tests/test_student_detail.py`
- `apps/profiles/tests/test_student_provisioning.py`
- `apps/profiles/views/student/student_views.py`
- `templates/profiles/students/detail.html`
- `templates/profiles/students/includes/current_enrollment.html`
- `templates/profiles/students/includes/enrollment_history.html`

### current_campus_assignment

- `apps/profiles/student/models/student_models.py`
- `apps/profiles/tests/test_campus_assignment_creation.py`
- `apps/profiles/tests/test_campus_assignment_end.py`
- `apps/profiles/tests/test_campus_assignment_transfer.py`
- `apps/profiles/tests/test_enrollment_creation.py`
- `apps/profiles/tests/test_student_assignment_integration.py`
- `apps/profiles/tests/test_student_detail.py`
- `apps/profiles/tests/test_student_provisioning.py`
- `apps/profiles/views/student/student_views.py`
- `templates/profiles/students/detail.html`
- `templates/profiles/students/includes/campus_history.html`
- `templates/profiles/students/includes/current_campus.html`

### covering_date

- `apps/assignments/services/allocation_service.py`
- `apps/assignments/views/allocation_choices.py`
- `apps/bookings/selectors.py`
- `apps/profiles/student/models/managers/campusAssignmentQuerySet.py`

### allocation_strategy

- `apps/accommodations/forms/building_forms.py`
- `apps/accommodations/migrations/0001_initial.py`
- `apps/accommodations/migrations/0003_canonical_manual_strategy.py`
- `apps/accommodations/models/building/building_model.py`
- `apps/accommodations/services/building_service.py`
- `apps/accommodations/views/records.py`
- `apps/accounts/dashboard.py`
- `apps/assignments/admin.py`
- `apps/assignments/migrations/0001_initial.py`
- `apps/assignments/migrations/0002_initial.py`
- `apps/assignments/models/allocation_request.py`
- `apps/assignments/services/allocation_service.py`
- `apps/assignments/tests.py`
- `apps/assignments/views/allocation_choices.py`
- `apps/assignments/views/allocation_views.py`
- `apps/bookings/services/booking_service.py`
- `apps/bookings/tests.py`
- `apps/bookings/views.py`
- `apps/profiles/tests/test_identity_provisioning.py`
- `apps/profiles/tests/test_staff_concurrency.py`
- `apps/profiles/tests/test_staff_directory.py`
- `apps/profiles/tests/test_staff_provisioning.py`
- `apps/profiles/tests/test_student_assignment_integration.py`
- `templates/accommodation/records_table.html`
- `templates/accounts/dashboard/booking_queues.html`
- `templates/assignments/allocation_action.html`
- `templates/assignments/allocation_prepare.html`
- `templates/assignments/allocation_request_detail.html`
- `templates/assignments/allocation_request_list.html`
- `templates/assignments/includes/filter_actions.html`
- `templates/bookings/includes/staff_ticket_record.html`
- `templates/bookings/staff/booking_decision.html`
- `templates/profiles/staff/includes/building_responsibility.html`

### BookingHold

- `apps/accommodations/tests.py`
- `apps/accounts/tests/test_dashboard.py`
- `apps/assignments/services/commitment_queries.py`
- `apps/assignments/tests.py`
- `apps/bookings/migrations/0001_initial.py`
- `apps/bookings/models/__init__.py`
- `apps/bookings/models/booking_models.py`
- `apps/bookings/services/booking_service.py`
- `apps/bookings/tests.py`
- `apps/bookings/views.py`

### AllocationRequest.Source

- `apps/accounts/dashboard.py`
- `apps/assignments/services/allocation_service.py`
- `apps/assignments/views/allocation_views.py`
- `apps/bookings/services/booking_service.py`
- `apps/profiles/tests/test_staff_directory.py`
- `apps/profiles/tests/test_student_assignment_integration.py`

### ready_for_accommodation

- `apps/profiles/student/models/managers/studentQuerySet.py`
- `apps/profiles/student/services/student_service.py`
- `apps/profiles/tests/test_student_lookup.py`

## Continuous placement dependencies

| Entry point | Write boundary and downstream dependency |
| --- | --- |
| Student provisioning and import creation | Account claiming, admission default and explicit housing eligibility flow through provisioning and profile services. |
| Enrollment detail, progression and directory | Current program is an effective primary record. Progression records the previous year of study and actor. Academic calendar classification stays on the original record. |
| Campus placement and student profile | Effective start is inclusive and end exclusive. Profile and directory use the campus-local date. History remains independently accessible. |
| Campus and building authorizations | Campus mutation serializes on the student. End or change a conflicting building authorization before closing the campus. Review annual histories before treating them as continuous. |
| Import dry run and apply | Canonical student building ID is optional. Campus context is checked in the form, the reviewed plan captures building configuration and history, and apply revalidates within the row transaction. |
| Discovery and direct allocation | Read and write paths check the dated student-to-building authorization. Group members must qualify for the same building. |
| Transfer | Destination choices and service checks use effective placement. Physical departure and source residence remain separate from changing institutional authorization. |
| Historical building strategy | Building administration, allocation creation, queue actions, booking fulfillment and migration history remain downstream A2/A3 consumers. |
