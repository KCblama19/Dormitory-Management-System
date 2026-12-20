# A5 accommodation-first architecture

Baseline `5777536678bb4a7adecdeefe9079b230ac367d23` on `feature/production-readiness`. A5.1 addresses the student provisioning friction found in UAT-03. A5.2 simplifies the accommodation roster flow. A5.3 retains its own acceptance checkpoint.

## Product decisions

- CampusDorm manages accommodation. Its operational responsibilities are institutional student identity, account access, admission and housing eligibility decisions, campus placement, building authorization and housing commitments.
- Academic year, admission cohort, program enrollment, campus placement and physical occupancy represent independent facts. Academic year classifies records. Program, progression, cohort and expected graduation are optional institutional references. A dated enrollment is a claim about an actual program relationship.
- Students can be provisioned, authorized, booked, allocated, checked in, transferred and checked out with no enrollment. A building's booking period retains its independent scheduling classification.
- Campus placement, building authorization and enrollment continue until an explicit effective change or end. Preserve their original references, dates and review decisions. Graduation and academic progression have no automatic housing consequences.
- Global administrators decide campus and building authorization. Admission and housing eligibility are independent. A student needs effective compatible building authorization for housing. Institutional authorization alone commits no bed.
- A2 exact-bed requests retain explicit participant-to-bed mapping, unanimous group consent before holds and atomic conversion of exact holds to reservations by an authorized reviewer. All operational buildings support the three A3 allocation methods. Scoped staff can execute system-selected automatic allocation and prepare human-selected proposals. Scoped managers and global administrators can finalize human selections directly within their authority. A4 retains explicit dated check-in, physical transfer and departure. Existing commitments require an authorized housing decision before release.
- Preserve the academic catalog, enrollment, progression and historical records. Use recorded facts for enrichment and keep missing values empty. Apply existing object scope to private student information and keep any future import or reference interfaces scoped.

## Source dependency inventory

| Workflow | Checkpoint behavior and dependency |
| --- | --- |
| Individual provisioning | `StudentCreateView`, `StudentProvisioningForm` and `IdentityProvisioningService` create an institutional ID and an unclaimed linked account. The ordinary web form starts at Accepted and Eligible and can call the campus/building services in the same transaction. Optional enrichment uses the authorized student detail and enrollment workflow. |
| Student detail and directories | `Student.current_enrollment`, academic display properties and `StudentQuerySet.with_directory_context()` derive program information from effective enrollment. Empty program display is neutral. Campus selectors use effective intervals and campus-local dates. Explicit academic filters still select matching classified records. |
| Campus placement | `StudentAssignCampus.academic_year` was a required protected reference even though `covering_date()` already used start-inclusive, end-exclusive dates and reviewed-record exclusions. Creation now accepts an optional active year. Ordinary transfer accepts a separate optional destination year, keeps the source reference and snapshots, and works when the source year is inactive or absent. |
| Building authorization | `BuildingPlacementService` locks the student and institution, resolves a single effective campus and checks scope, compatibility and overlap. It uses neither program enrollment nor year classification. |
| Booking | `bookings.selectors` and `BookingService` use account state, admission, eligibility, building authorization, scheduling windows, exact mapping, capacity and holds. `BookingPeriodService` separately requires classification for new periods and protects an existing classification on edit. Legacy unclassified periods remain identifiable. A new building using student self-booking still needs an appropriately classified period. The owner can review this independent scheduling requirement in a future checkpoint. |
| Administrative allocation | `AllocationService`, allocation selectors and the workspace use the effective campus and building, operational inventory, status, existing commitments and actor scope. Enrollment and academic year are outside those predicates. |
| Physical housing | Assignment and transfer services enforce local dates, authority, inventory and outstanding commitments. Coordinated cross-campus transfer accepts an optional destination year. The existing plan evidence records a year ID or null. Review and completion continue to compare the plan and revalidate supplied references. Source placement is closed and destination placement applied only when the physical move completes. |
| Roster imports | Standard and advanced CSV/XLSX imports resolve campus names or codes and campus-scoped building names or codes. Existing identifiers remain supported. Campus-only rows may omit year. Enrollment still needs a real program, year and start date. `planner`, `academic_updates`, `plan_payloads` and execution preserve reference snapshots, locking and stale-review checks. Creation/import fallbacks and update-only blank defaults keep their established behavior. |
| Historical reconciliation | `history_review_service` can compare an unclassified continuous campus source with an explicitly classified annual record. It requires signed evidence and a reviewed reason, treats a missing annual classification as insufficient evidence for this workflow, and leaves recorded decisions intact. `check_placement_history` reports date overlaps and can serialize null classification. |
| Reports and dashboards | Academic-year catalog counts and explicit filters group classified references. Operational dashboard counts and housing queues use state, scope and dated relationships. Campus detail derives its current indicator from the authoritative campus-local interval, while the campus directory displays lifecycle status and the optional year. |
| Persistence | `AcademicYear` is global and enforces at most one current year. Enrollment and progression retain their protected references. Profiles 0010–0014 linked historical decisions and enforced continuity. Profiles 0016 removed the old annual uniqueness constraint. The campus PostgreSQL exclusion constraint operates on student and date range and excludes reviewed annual duplicates. |

## Checkpoints

### A5.1 Accommodation independence and provisioning

Deploy `profiles.0017_optional_campus_placement_academic_year` before using the revised flows. It drops `NOT NULL` on the placement classification column and retains the foreign key, existing rows and interval constraints. There is no backfill. PostgreSQL can reverse the schema change while every placement is classified. Once unclassified rows exist, a rollback to the old constraint requires an explicit owner-approved data decision or restoration to a compatible deployment point. Never infer classifications to make a rollback pass.

Verify fresh initialization and baseline upgrade on disposable PostgreSQL. Exercise no-academic onboarding, placements, exact-bed booking, allocation, arrival, transfer and checkout. Check booking-period rules, import preview and execution, signed history, stale review, and existing reservations and occupancy. Replay the authenticated provisioning form and credential receipt.

### A5.2 Standard import and institutional reference resolution

The primary student template has eleven fields for identity, account email, campus, building and placement start. The advanced template retains the legacy academic, admission, eligibility and actual-arrival fields. Existing workbooks, staff imports and legacy IDs continue through the bounded parser and the same planner.

A selected university scopes references and supports mixed campuses in that university. Batch-local source mappings bind alternate labels to existing records. A campus or building named on the row takes precedence over a creation default. Building defaults apply only to their own campus. Accommodation-ready creation defaults to Accepted and Eligible. Identity-only creation defaults to Accepted and Pending. Update-only can use reference scope and mappings while leaving unmentioned student and account state intact.

Deploy `profiles.0018_student_import_reference_config` for the additive batch JSON field. The student configuration digest versions the new contract. Unconfirmed A5.1 student previews require revalidation. Previously queued student rows awaiting processing require a new reviewed import. The existing row evidence continues to bind source values, resolved institutional identities and the current placement and account state. [A5.2 acceptance](A5_2_IMPORT_SIMPLIFICATION_ACCEPTANCE.md)

### A5.3 Optional academic reference data, catalog import and privacy

Optional academic enrichment has three levels. A student can have no academic data, a basic academic reference, or a formal enrollment with history. Accommodation predicates use identity, admission, eligibility and effective placement or authorization across all three levels.

The protected one-to-one student reference records independently known program, admission cohort, year of study and expected graduation. Its program supplies degree, academic level, major, department and standard duration through the global catalog. The admission cohort identifies institution entry and is never inferred from campus placement or enrollment. StudentEnrollment.academic_year continues to identify the original program enrollment cohort. The current formal primary enrollment supplies authoritative program, study year and graduation facts. Designating a formal primary clears superseded basic program facts in the same transaction and records the decision. Admission cohort stays intact.

Global administrators manage references and create reviewed catalog records. Students see academic summaries through their existing own-profile access. Building staff and managers use their existing accommodation scope. Advanced student rosters explicitly map reference columns and retain their formal enrollment contract. Catalog imports preview and create global definitions with explicit existing dependencies and skip identical records. [A5.3 acceptance](A5_3_ACADEMIC_REFERENCE_ACCEPTANCE.md)

## Related checkpoints

[Architecture alignment inventory](ARCHITECTURE_ALIGNMENT_INVENTORY.md) · [Alignment migrations](ACCOMMODATION_ALIGNMENT_MIGRATION.md) · [P13.1 security and production configuration](P13_1_SECURITY_CONFIGURATION_ACCEPTANCE.md) · [P13.2 functional and accessibility acceptance](P13_2_FUNCTIONAL_ACCESSIBILITY_ACCEPTANCE.md)
