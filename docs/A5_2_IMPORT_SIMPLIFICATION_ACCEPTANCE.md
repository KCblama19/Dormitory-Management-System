# A5.2 accommodation-first student import acceptance

Baseline `1abb346aee79fff9b72e7eae01d3349387f4b163` on `feature/production-readiness`. The A5.2 checkpoint is the commit containing this report. [A5 architecture and source inventory](A5_ACCOMMODATION_FIRST_ARCHITECTURE.md)

## Import contracts

- The standard CSV and XLSX have exactly `student_id`, `first_name`, `middle_name`, `last_name`, `date_of_birth`, `gender`, `nationality`, `account_email`, `campus`, `building` and `campus_start_date`. The advanced downloads retain all 21 prior columns and add `campus`, `building` and `building_code`. Exact headers take precedence over header aliases when suggesting the mapping. Legacy accepted columns and the staff templates remain available. XLSX columns remain text-formatted and include field instructions. CSV remains UTF-8 with a BOM.
- University context scopes campus resolution across the roster. Campus names and codes match case-insensitively after trimming surrounding whitespace. Building names and codes resolve within the chosen campus. The importer rejects ambiguous and inactive records, conflicting reference columns and explicit choices outside the selected scope. Administrators can enter batch-local aliases as `source campus = existing campus` or `existing campus | source building = existing building`. The configuration binds each mapping target to its existing record. The workbook still accepts legacy university and campus codes and campus and building IDs.
- Explicit row references and values take precedence over creation defaults. Campus and building defaults apply during creation only. A default building applies on its own campus. An accommodation-ready row without a building on a different campus must name a building there. A context-only identity row creates no institutional placement. New students default to Accepted and Eligible for accommodation-ready imports and Accepted and Pending for identity-only imports. Existing profiles can use university scope and mappings during update-only imports and retain omitted admission, eligibility and account restrictions.
- Placement dates are effective dates. The batch target check-in date evaluates readiness. An explicitly imported actual arrival timestamp retains campus-timezone validation. Ordinary building authorization keeps its audited import reason. Campus placement can omit academic year and building authorization can proceed without enrollment. Explicit enrollment retains the program, year and start-date requirements. Import authorization leaves bookings, holds, bed reservations and occupancy to their existing workflows.

## Review and deployment

Deploy `profiles.0018_student_import_reference_config` before enabling the revised workflow. It adds one batch JSON field with an empty default for existing rows. Fresh PostgreSQL initialization was exercised by the Django test runner. On a separate disposable database, seeding at `profiles.0017` and applying `0018` preserved the pre-existing batch, classified campus placement, building authorization and reservation row. A comparison of the stored rows found no changes outside the new column.

The student configuration digest binds the reference contract, university context and mappings alongside the existing defaults and column mapping. Review records retain original mapped values and canonical campus, building and university evidence. Execution acquires the existing reference locks in institutional order and replans from the original row. A changed configuration invalidates confirmation. Changes to resolved records, relationships, account state or placement evidence cause the affected reviewed row to fail without applying its writes. Unconfirmed A5.1 student previews require a fresh preview. Previously confirmed A5.1 pending rows are recorded as stale and require a new import. Staff reviewed-plan compatibility uses the existing configuration digest.

## Changed areas

| Area | Files |
| --- | --- |
| Reference and batch contracts | `apps/profiles/bulk_import/{schema,references,defaults,models,batch_service}.py`, `apps/profiles/migrations/0018_student_import_reference_config.py` |
| Preparation, review and execution | `apps/profiles/bulk_import/{preparation,planner,academic_updates,updates,plan_payloads,execution}.py` |
| Configuration and preview | `apps/profiles/bulk_import/{workflow_forms,templates,views}.py`, `templates/profiles/imports/{configure,detail,upload,rows}.html` |
| Regression coverage | `apps/profiles/tests/test_profile_import_{source,references,preparations,workflow}.py` |
| Architecture | `docs/A5_ACCOMMODATION_FIRST_ARCHITECTURE.md` |
## Authenticated browser exercise

Headless Chrome 158 at 1440 × 1000 downloaded the standard CSV, uploaded a fictional 12-student roster, accepted its field mappings, and displayed the four resolved placements with effective admission and eligibility. The roster used both campus names and codes, building names and codes, and the explicit 明向校区 mapping. It distributed three students each across Building A and Building B at Mingxiang Campus and Yingxi Campus. The administrator confirmed the import, the existing worker processed it, and the administrator reauthenticated to obtain the 12-row credential receipt and opened each resulting student record.

At 390 × 844, the administrator configured an update-only roster with university context, reviewed an identical placement, and updated the student's given name. The configuration page fit the viewport. PostgreSQL confirmed 12 unclaimed accounts, Accepted admission, Eligible housing eligibility, the expected campus and building authorizations, and no academic-year classifications, enrollments, actual arrivals, assignments, booking requests or holds for the roster. The update preserved the student's account and institutional status. The fixture also retained its separate pre-existing reservation.

The browser evidence covers Chromium and these two viewport sizes. The database checks used fictional data on disposable PostgreSQL 18.6 servers. The configured application and owner-preserved databases were outside verification.


## Automated verification

- On the pinned Django 5.2.20 and psycopg 3.3.9 runtime, all 338 focused import and production-settings tests passed in 20.737 seconds. The complete PostgreSQL regression passed all 1,424 tests in 196.368 seconds with four workers. Both runs used temporary test-only MD5 password hashing. Repository settings and dependency pins stayed intact.
- Django system checks, migration drift, and Git whitespace checks passed. The browser exercise and seeded upgrade used the existing local Django 5.2.13 runtime. The pinned regression independently exercised fresh migration initialization and the existing migration and rollback tests.
