# P13.3 concurrency prerequisite

Baseline `45935576adae9ee92ee2205bc8ea85b280434f02` retained an authority check that reread the account and staff profile. A suspension, demotion or reassignment could still commit between that read and the protected write. The P13.3-R research measured exact-bed and transfer races and rollback. Its published results and provenance remain in the [performance evaluation](research/CAMPUSDORM_PERFORMANCE_EVALUATION.md).

| Requirement | Reconciliation |
| --- | --- |
| Account and building authority during housing writes | Booking, allocation, assignment and transfer mutations hold shared PostgreSQL locks on the acting account and, for staff, the current staff profile. They keep these locks through commit. When a revocation already holds either row, the operation returns a retryable conflict. After revocation commits, the policy uses fresh values and denies the operation. Read-only review paths can still load a fresh actor without locking. |
| Roster and institutional reference mutations | Student writes, enrollment, academic references, history confirmation and campus and building placement hold the acting account through the decision. The existing student, year, catalog and building locks still protect the reviewed target. The import worker already checks the confirmer and locks the account, batch and row in the row transaction. |
| Catalog and program mutation | Catalog writes hold the administrator's account. Case-insensitive PostgreSQL unique constraints arbitrate concurrent code creation for departments, degrees, majors and programs, year names, and major names within departments. Existing catalog dependency locks protect program and enrollment changes. |
| Lock acquisition | Existing accommodation hierarchy and sorted student and bed locks remain in use. Staff authority locks the profile before the account, matching the staff lifecycle. The authority lookup uses `NOWAIT` where a revoker may already be holding rows. Current-year switches lock the target and existing current year in primary-key order. |
| Booking, allocation and transfer invariants | The existing write transactions, stale-review checks and capacity constraints continue to govern bed holds, exact reservations, check-in and physical transfers. |

Migration `profiles.0020` rejects pre-existing case-colliding rows. Check for conflicts on a release snapshot before migration and resolve any collisions through an institutional decision. The migration preserves existing spelling and references.

The placement-filtered directory, import throughput, production workload and tail latency remain performance questions. They do not change the scope of the original measurements.

Verification used a disposable PostgreSQL 18 cluster and the benchmark test settings with ordinary planner settings. An initial 101-test run reported three PostgreSQL out-of-memory errors in the exact approval strategy replay. With reduced shared buffers and connection capacity in the disposable cluster, the 43-test focused replay passed, including that approval case, the account and manager races, and the case-insensitive creation race.

The subsequent full regression exposed positive service tests that supplied fabricated or unsaved administrator identities. The academic-year, enrollment and staff service fixtures now persist their acting administrators so the real authority locks execute. The existing outcome and denial assertions are retained.
