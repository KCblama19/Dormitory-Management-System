# UAT-D11.1 Dependent campus and building selection

## Checkpoint

Started on `feature/production-readiness` at P13.6 acceptance commit `f1dfbd29671e3be0acd623a1df23b4477b9dc3cb`. The checkpoint uses the existing server-rendered forms, searchable selects and allocation workspace. It requires no schema change.

| Workflow | Implementation |
| --- | --- |
| Student provisioning | Campus and designation are optional. The building control starts disabled without a campus. It displays buildings on the chosen campus by ID and clears a building when the campus changes. The server independently checks the pair and submits dates, reason and compatibility to the existing provisioning and placement services. |
| Existing student placements | The campus placement creation form shares the building control and retains its campus-local arrival validation. Building designation starts with the student's currently effective campus when available. Changing the campus only changes options. The chosen date and the institutional record still govern whether the service can authorize the building. |
| Staff provisioning and responsibility | Campus appears before building. Campus options come from the actor's existing destination building queryset. Responsibility starts on the current building's campus, with the current building excluded as a transfer destination. The full-page transfer form is available through the same link used to open the modal. Campus is form input. Staff persistence continues to store building and role. |
| Administrative allocation | The existing student record link starts with the effective destination and eligible student. The general workspace exposes campus then building to global administrators. Building-scoped operators see their fixed destination. Search, pagination and submitted students are evaluated against the selected scoped building and expected arrival. An ineligible retained student is marked for removal or correction. |
| Allocation review | A signed destination and schedule marker clears carried room, bed and recommendation choices when campus, building or a schedule date changes. Affected confirmations return to review. Existing exact mapping signatures and the locked services continue to govern the final decision. |

## Verification

The D11.1 fixture uses disposable PostgreSQL 18.6, a fictional institution and duplicate building names and codes on two campuses. The planner retained its defaults, including nested loops and JIT. Automated coverage includes matching and cross-campus bindings, out-of-scope buildings, roster revalidation, review invalidation, and existing provisioning, placement and housing workflows.

The pinned verification runtime used Python 3.10.11, Django 5.2.20, psycopg 3.3.9, cryptography 51.0.1 and sqlparse 0.6.1. The focused suite passed all 170 tests in 36.845 seconds with three workers and a test-only MD5 password hasher. The full PostgreSQL regression passed all 1,507 tests in 396.356 seconds using the same three-worker configuration, including the existing migration rollback and concurrency coverage. PostgreSQL shut down after test database teardown. The checks `manage.py check`, `manage.py makemigrations --check --dry-run`, `node --check` for the project JavaScript and `git diff --check` passed.

Authenticated Chrome 159.0.8154.107 verification passed in the administrator workspace at 1440 × 950 and 390 × 844. The fixture used two buildings named Birch Hall with the same building code.

| Browser evidence | Observed result |
| --- | --- |
| 1440 px, student provisioning | Arrow keys and Enter selected the campus and building. Changing campus cleared the previous building and exposed only the same-name building on the new campus. The native select value agreed with the enhanced combobox. |
| 1440 px, staff provisioning and responsibility | Selecting a campus exposed its building. The transfer modal opened with the staff member's current campus and no eligible destination in that campus because the fixture contained only their current building there. |
| 1440 px, student profile allocation launch | The profile link opened allocation with campus, building and eligible student selected. Changing the destination and searching again flagged the existing roster selection as ineligible. |
| 390 px, general allocation workspace | Campus selection enabled the correct building. Roster search displayed the destination's eligible student at the selected arrival date. The workspace fit the viewport without horizontal scrolling. |
| 1440 px, JavaScript disabled | The staff detail link opened a full-page transfer form with the existing campus preselected. A native cross-campus transfer succeeded with a matching pair. A mismatched allocation pair was rejected. Correcting the building returned the eligible roster. |

The JavaScript-disabled forms use labeled native lists that retain all authorized buildings and validate the pair on submission. Live filtering and automatic clearing require JavaScript. In the allocation workflow, submitting Find students or continuing the workflow revalidates the roster. The transfer GET only displays the confirmation form, and the regression test continues checking for CSRF-protected mutation and verifies unchanged staff responsibility after GET and a rejected POST.

## D11.2 read-only investigation

`allocation_candidates(building, day)` in `apps/assignments/views/allocation_choices.py` is the advisory roster. It joins a student's building designation to its campus placement, checks both effective intervals at planned arrival, and uses the exact building and matching campus IDs. It excludes reviewed campus history and students with active commitments. Its joined interval query relies on the PostgreSQL exclusion constraints. `AllocationService._validate_student` independently queries `StudentBuildingPlacement.objects.effective_on(start_date)`, which also rejects ambiguous effective campus or building records. The placement intervals are start-inclusive and end-exclusive.

| Student situation at expected check-in | Current roster and administrative allocation result |
| --- | --- |
| No campus placement | Excluded. The service requires an effective designation attached to a matching effective campus placement. |
| Campus placement without a designated building | Excluded. A campus placement alone cannot satisfy the exact designation check. |
| Matching campus and building | Eligible for roster discovery if the student and destination also pass account, admission, housing eligibility, population, gender and commitment checks. A reservation additionally requires available compatible inventory and an authorized decision. |
| Different designated building on the destination campus | Excluded. The service requires the exact destination building. |
| Different campus | Excluded. The placement campus must equal the destination building's campus. |
| Existing reservation or occupied assignment | Excluded regardless of the destination or planned dates. `student_allocation_commitments` treats `RESERVED` and `CHECKED_IN` as active commitments. In the service, an otherwise eligible student fails with an active-assignment conflict. An unresolved allocation member or accepted participation in an open booking can also block the operation. |

`AllocationService.review_roster` takes the authorized destination and runs advisory operational, schedule and member validation. The destination's calendar applies. Arrival must be on or after campus-local today, the deadline must be on or after arrival, optional checkout must be after arrival, and grace must be nonnegative and keep the final date in range. Date eligibility is checked at expected check-in. Neither enrollment nor similarity between building names enters the decision.

`execute_automatic`, `save_selected_proposal` and `finalize_selected_allocation` join the existing atomic `_start_allocation` path. Legacy automatic and manual entry methods delegate to that path. It locks students in primary-key order, then shares locks on the university, campus and building, reloads and locks the actor, revalidates authority, schedule and commitments, and validates or selects inventory under its existing locks. Active global administrators or active building operators may execute Automatic or prepare Recommended and Manual within scope. A global administrator or the building's manager can finalize a human-selected mapping. Proposal saving writes the request, members and selected beds for approval. Finalization creates the exact reservations. `refresh_recommendation` and `revise_manual_selection` use atomic `_revise_proposal` to validate and replace an open proposal. `confirm_recommendation` and `approve_manual_allocation` use atomic `_approve_proposal` to verify the saved mapping and reserve under lock. Proposal review compares the submitted snapshot with the saved mapping and the final write rechecks inventory.

No administrative allocation strategy or proposal path creates, moves, ends or rewrites campus placement or building designation. They read designation. Coordinated physical transfer is a separate lifecycle operation with its own placement logic in `apps/assignments/services/transfer_placement.py`.

Institutional placement writes are separate. `CampusAssignmentService.assign_student` (global administrator) atomically creates a campus interval after locking the actor and student, checking the active hierarchy, optional academic year, conflicts and, where supplied, the reviewed timezone. It can call `BuildingPlacementService.authorize` in the same transaction. `IdentityProvisioningService.provision_student` can wrap both as part of the account and profile transaction. Campus `transfer_student` and `end_assignment` are separate atomic global-administrator decisions. They protect current versions and enforce an end or transfer date strictly after the source start. Campus transfer closes the source and creates the destination without designating a building. Campus changes check whether existing building authorizations extend beyond the new campus end.

`BuildingPlacementService.authorize` requires a global administrator, one unambiguous campus interval covering the start, a compatible active building within that campus, a reason and no overlapping designation. It locks the actor and student and shares hierarchy locks. `end` locks the actor, student and designation, checks the end date is strictly after the designation start, requires a reason, and blocks applicable open housing decisions. `change` wraps `end` and `authorize` in one atomic operation. These methods preserve physical commitments. The new building authorization inherits its campus interval's end date where one exists.
