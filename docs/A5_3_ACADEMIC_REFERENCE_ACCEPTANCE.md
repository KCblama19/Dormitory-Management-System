# A5.3 optional academic references, catalog imports and privacy

Implementation baseline `3c57cb896ebcd2a882e5e48f675f8d4d7c3b6e13` on `feature/production-readiness`. The A5.3 checkpoint is the commit containing this report. [Accommodation-first architecture](A5_ACCOMMODATION_FIRST_ARCHITECTURE.md)

## Academic records and authority

- A student can have no academic information, basic institutional references, or formal enrollment and history. Campus and building authorization, housing eligibility, bookings and physical housing stay independent of academic information.
- `StudentAcademicReference` records optional program, admission cohort, year of study and expected graduation with timestamps and administrator provenance. A past academic year can be selected as the institution entry cohort even if another year is current. New catalog selections must be active. A previously recorded selection remains readable when deactivated. Language programs prohibit a year of study. Standard degree duration is catalog information and does not constrain recorded study year.
- An effective primary enrollment supplies program, year of study and expected graduation. Designating a primary, including a future-dated primary, atomically clears the superseded reference values and records an audit entry. A future-dated primary reserves authority at designation so its effective date can arrive without an intervening write. Admission cohort remains independently editable and survives enrollment, campus placement and calendar changes.
- Formal enrollment can prefill basic program facts. The administrator supplies the real start date and program enrollment cohort. Historical program enrollment continues to use `StudentEnrollment.academic_year`. Existing enrollment, progression, correction and reconciliation records retain their meaning.
- Global administrators edit references and manage catalog imports. A student can view their own summary and history using the existing object scope. Student directory access, roster preview and export scope, roommate information, booking interactions and credential delivery retain their existing authorization. Building staff and managers receive no academic permissions.

## Imports

The standard student CSV and XLSX retain the eleven A5.2 columns. Advanced student imports add `reference_program`, `admission_cohort`, `reference_year_of_study` and `reference_expected_graduation_date`. Program name and code matching rejects ambiguous results. Blank fields preserve current values. Basic program facts cannot accompany formal enrollment fields. The admission cohort can accompany either. The existing student import planner and worker revalidate signed-off evidence, including reference versions and resolved catalog targets. Older unconfirmed student reviews need a fresh preview. Queued older student rows become stale without applying institutional writes. Staff reviewed-plan compatibility is preserved.

| Catalog | CSV and XLSX columns |
| --- | --- |
| Academic years | `name, start_date, end_date` |
| Departments | `code, name` |
| Degrees | `code, name, academic_level, duration_years` |
| Majors | `code, name, department_code` |
| Programs | `code, name, program_type, instruction_language, degree_code, major_code` |

Each catalog page links to its upload and templates. An import contains one catalog type and up to 250 rows. Preview classifies each row as CREATE, SKIP, CONFLICT or INVALID. A batch with conflicts or invalid rows requires a corrected upload. Confirmation binds the source and preview to its administrator for 30 minutes, locks and rechecks the referenced records, and writes all creates in one transaction through the catalog services. Existing records are only read for matching. Missing dependencies require their own catalog import. Academic years imported this way start with no current-year designation.

## Deployment and retention

Apply `profiles.0019_student_academic_reference` with the application migrations. It adds one protected table and a positive-year check. There is no data migration. Program and year references prevent catalog deletion while present. A previously recorded reference row remains identity history after the editable fields are cleared and participates in the existing student deletion blockers. Reversing the migration would drop the reference table and its data. Once references have been recorded, any rollback across the schema change requires an explicit retention decision.

## Changed areas

| Area | Files |
| --- | --- |
| Academic references | `apps/profiles/student/{models/academic_reference,services/academic_reference_service,forms/academic_reference_forms}.py`, model registry and profiles migration 0019 |
| Enrollment and profile | Enrollment service, forms, views and templates, student detail and academic reference form, profiles URLs, and campus placement year labels |
| Advanced roster import | `apps/profiles/bulk_import/{academic_references,schema,templates,planner,plan_payloads,batch_service,execution}.py`, private import preview template |
| Catalog import and catalog protection | `apps/profiles/academic_catalog/{imports,import_views,program_service}.py`, academic year service and delete view, catalog list and import templates |
| Regression coverage | `test_academic_references.py` and updated assertions for the explicit enrollment cohort, summary empty state and advanced template |

## Verification

- Fresh initialization applied all migrations on an isolated PostgreSQL 18.6 cluster. Django system checks and migration drift passed. The seeded upgrade from A5.2 compared the rows of seven academic, import and accommodation tables across migration 0019. All comparisons matched and the new reference table was empty after upgrade.
- The 111 focused academic-reference and student-detail tests passed on Django 5.2.20 and psycopg 3.3.9 using temporary test-only MD5 password hashing.
- Full PostgreSQL regression passed all 1,433 tests in 226.452 seconds with four isolated workers and the same test-only hashing. The run included production settings, migration and rollback, accommodation continuity, enrollment progression and completion, and roster workflow coverage. Git whitespace checks passed.

## Authenticated Chrome acceptance

- At 1440 × 1000, a global administrator reviewed and confirmed all five fictional catalog imports in dependency order, downloaded the programs CSV template, and provisioned a new student with campus and building authorization. The resulting profile displayed the neutral academic empty state. An advanced roster update mapped and imported basic program, admission cohort and study year through the existing preview and worker.
- At 390 × 844, the basic summary displayed the program-derived degree, academic level, standard duration, major and department. The administrator edited the reference without enrollment dates and opened the formal enrollment form. Program prefilled and both date and program enrollment cohort required explicit selection. The profile displayed the formal enrollment and the separate admission cohort, and the enrollment record appeared in history.
- The student signed in and saw their own academic summary. Chrome received HTTP 404 for another student's profile and HTTP 403 for building staff requests to the profile, academic edit and catalog import URLs.

Browser acceptance used the project's local assets and blocked external CDN assets. It exercised the workflows at both viewport sizes and measured the mobile academic panel, with CDN-dependent presentation outside this run. Verification used fictional data and disposable PostgreSQL databases.
