# A5-R integrated accommodation-first acceptance

Verification ran on `feature/production-readiness` from accepted A5.3 checkpoint `d8edfe7b56d95b442c6661c8ce6cee094dc4cb49`. The migration origin was P13.2 checkpoint `5777536678bb4a7adecdeefe9079b230ac367d23`. The local Git comparison identified exactly three added migration files and no modifications to baseline migration files. The earlier architectural and browser decisions remain in the [A5 architecture](A5_ACCOMMODATION_FIRST_ARCHITECTURE.md), [A5.1 acceptance](A5_1_ACCOMMODATION_INDEPENDENCE_ACCEPTANCE.md), [A5.2 acceptance](A5_2_IMPORT_SIMPLIFICATION_ACCEPTANCE.md) and [A5.3 acceptance](A5_3_ACADEMIC_REFERENCE_ACCEPTANCE.md).

## Cumulative migration rehearsal

The rehearsal used a fresh PostgreSQL 18.6 cluster under the task's disposable directory, bound to loopback port 56423. Before migration the runner asserted the selected database `dorm_a5r_disposable`, the dedicated role, port and cluster data directory. Django tests used `test_dorm_a5r_disposable` on that same cluster. The runner disabled dotenv loading and supplied explicit temporary settings. It used the local Django 5.2.13 and psycopg 3.3.9 runtime with test-only MD5 hashing. The configured application and the three owner-preserved databases received no connections.

Django's migration executor built the P13.2 graph at `profiles.0016_remove_annual_campus_uniqueness` with the other apps at their baseline leaves. The fictional fixture included administrator, student and scoped staff accounts, a completed import batch and row, an academic program and years, a completed historical enrollment, a historical campus interval, current classified campus placements, building authorizations, physical inventory, a classified booking period and separate reserved and checked-in assignments.

After applying each migration individually, ordered PostgreSQL JSON row comparisons matched all 37 baseline rows across 46 tables, of which 22 were populated. The comparison excluded Django's migration and content-type bookkeeping and projected out the newly introduced batch column. The classified and historical foreign keys, status and date fields, existing reservation and occupancy timestamps, assignment provenance, and import evidence all matched. Existing batch reference configuration initialized to `{}` and the new academic-reference table was empty.

### Rollback

With baseline-only data, reversal from `0019` through `0016` and re-upgrade preserved the baseline rows. A separate populated rollback probe recorded an academic reference and batch reference configuration and made one campus placement unclassified.

| Reversed migration | Observed effect |
| --- | --- |
| `0019` | Dropped the populated academic-reference table. |
| `0018` | Dropped the populated batch reference configuration column. |
| `0017` | PostgreSQL rejected restoration of the `NOT NULL` constraint with SQLSTATE `23502`. The null placement and the applied `0017` record survived. |

The earlier reverse steps had already committed. Forward reapplication preserved the unclassified placement and restored the empty table and default JSON without recovering the dropped values. Check the null-placement count and make the retention decision before reversing any step.

## Integrated workflows

One focused integration test follows three fictional students through the same authorized path. Each starts with the standard 11-column roster and no academic configuration. Each administrator-reviewed import creates the expected unclassified campus placement and building authorization without committing a bed. The administrator reauthenticates for the private credential receipt, and each student verifies the temporary credentials and birth date, sets a password and signs in. Existing import tests separately exercise mixed-campus names, codes and aliases, including a building name and code reused across campuses. The CSV and XLSX template tests assert the same eleven standard headers.

| Academic state at allocation and booking | Administrative reservation and check-in | Exact-bed booking, coordinated move and checkout |
| --- | --- | --- |
| None | Scoped staff automatic allocation, physical arrival and confirmed departure passed. | Student exact-bed selection, manager approval, arrival, administrator-coordinated cross-campus move and confirmed departure passed. |
| Basic reference | Same path passed with a program reference and no enrollment. | Same path passed. Updating study year left the reservation and institutional placement rows unchanged. |
| Formal enrollment | Same path passed with a primary enrollment. | Same path passed. Progression preserved the pending physical reservation. Enrollment completion after the move preserved occupancy and the institutional placement rows. |

All three bookings produced an exact hold and reserved the selected bed on approval. Check-in was explicit. The source remained occupied and its campus authorization effective after transfer approval. Physical completion checked the student out of the source, checked them into the destination and established the new institutional placement. Confirmed checkout released the destination bed. The academic change assertions compare complete assignment, campus placement and building authorization rows before and after each operation.

The initial focused run exposed fixture setup errors in the new coverage. Corrections were limited to the test and rehearsal fixtures. The corrected standalone integration test passed, and Django system checks and migration drift passed. An intermediate test invocation lost its explicit selector during shell argument handling and was stopped. No production code, settings or migration changes were needed.

The final focused PostgreSQL run passed all 207 tests in 115.937 seconds. It covered roster workflow and templates, credential delivery, academic reference and catalog review, enrollment and academic-year continuity, history review, allocation, bookings, housing lifecycle and the existing migration and rollback tests. Git whitespace checks passed.

## Remaining limitations and P13.3 concurrency

- The A5.3 report records the accepted 1,433-test full PostgreSQL run on pinned dependencies. This checkpoint uses focused verification on the installed runtime. It carries forward the earlier Chrome evidence and the outstanding P13.2 accessibility and production asset gates. This run uses Django's HTTP test client and real PostgreSQL services.
- Booking-period creation still requires its own academic-year classification. Campus placement, building authorization, allocation and physical housing remain independent of student academic information. Open historical reconciliation and unclassified legacy booking-period cases still require authorized review. [Alignment migration report](ACCOMMODATION_ALIGNMENT_MIGRATION.md)
- The known authority-revocation race remains open. A fresh actor or staff-scope read can precede a concurrent revocation before a write commits. Include catalog confirmation and direct academic-reference edits when testing that window. Both re-read the actor without locking it through commit. The roster worker already locks its actor. [P13.1 security acceptance](P13_1_SECURITY_CONFIGURATION_ACCEPTANCE.md)
- Catalog confirmation locks matched rows then replans. An absent case-insensitive key has no row to lock. Test concurrent creation and renaming of case variants, including catalog import against the ordinary catalog editor. Verify uniqueness, transaction outcomes and whether a fresh review is needed after a competing commit. Test concurrent dependency changes, deterministic lock order and recoverable conflict or retry behavior.
- Academic-reference edits and formal enrollment share the student lock. Direct reference updates lock changed catalog targets in year-then-program order. Test competing primary enrollment designation, reviewed roster execution and program restructure, deactivation or deletion. Also test concurrent catalog changes that introduce a second match for a reviewed program name or code, since a shared lock on the matched program protects that row alone. These catalog and reference cases are source-review risks for P13.3. This rehearsal did not reproduce their concurrent interleavings.

## Safe UAT upgrade requirements

1. With owner authorization, verify the target database identity, actual migration leaves and any pending historical reconciliation. Rehearse backup and restore on a private copy and record pre-upgrade baseline counts and relationship checks for students, placements, import batches, bookings, reservations and occupancy.
2. Pause application writes and profile-import workers for the cutover. Drain compatible work on the old release or retain the affected import evidence and explicitly re-review on the new release. A5.1 and A5.2 student previews need a fresh review. Previously queued old-contract student rows fail stale before institutional writes and must be resubmitted and reviewed. Do not carry over approvals for changed plans. Use the existing retention and credential controls.
3. Apply `profiles.0017`, `0018` and `0019` in order with the matching application version. Verify migration history and schema, compare pre-existing academic, account, import and housing rows, then smoke-test standard import, private credential receipt and account claim, exact-bed booking and physical housing before resuming writes and workers.
4. Record the last reversible point before accepting unclassified placements, batch reference mappings or academic references. Prepare a compatible restore or forward recovery plan before cutover and account for any writes since the backup. Obtain an explicit data-retention decision before a schema downgrade. Preserve recorded provenance and never infer missing classifications.
