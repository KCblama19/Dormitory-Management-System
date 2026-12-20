# CampusDorm recoverability evaluation

Two synthetic PostgreSQL database snapshots were backed up and restored into different clean databases. The comparison measured logical backup and restore, checked row counts and fingerprints, and tested the restored application's ability to serve requests and finish an explicitly resumed import. The P13.3-R and P13.4 result sets retain their original scope and provenance.

| Roster condition | Rows restored across 52 tables | Archive bytes | Dump | Archive verification | Restore | WSGI startup |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 8 scoped fixture students | 391 | 278,364 | 1.015 s | 0.157 s | 3.594 s | 2.328 s on a separate restore replay |
| 60 scoped fixture students | 600 | 286,027 | 1.719 s | 0.156 s | 7.328 s | 3.562 s |

A separate restore into a fresh database replayed the smaller archive in 5.484 seconds. It was used for the smaller startup measurement. Both startup probes returned HTTP 200. The larger worker resumed a two-row batch after one committed row and finished in 4.328 seconds, including the worker command but excluding Django initialization. It retained the original row outcome, completed the second row and left two distinct imported profiles and two credential envelopes. The owner-only credentials and summary endpoints worked, a credential from the pre-backup row decrypted, and the account completed claim and sign-in. The Django secret and Fernet key both had to match the source environment.

## Method

- The host reported an Intel Core i7-8650U and eight logical CPUs on Windows build 26300. PostgreSQL 18.6 was x86-64 with ordinary JIT and nested-loop settings. The runner used Python 3.10.11 and Django 5.2.20 with production settings and its ordinary password hasher. The P13.5 worktree was based on `95eba4d`.
- Both conditions included a university, campus, building, three rooms, six beds, manager/staff, campus and building authorizations, a consented group booking with two open holds, an approved exact-bed solo booking, four assignments with active and historical states, a transfer and a two-row import with a stored CSV and credential envelope. The larger sample also contained a Django admin audit entry. Each source held 63 applied Django migrations.
- PostgreSQL's native client wrote a custom-format archive at default compression. Full archive parsing and SHA-256 verification were timed together. Restore ran as one transaction without applying source role grants. Timings used the Python monotonic clock around the actual client processes. WSGI measurement covered importing the application after the benchmark entry point had imported its dependencies. The readiness probe ran afterward.
- For every application and Django table, the verifier fingerprinted ordered row JSON using a deterministic sort and compared both cardinality and digest before smoke tests altered sessions or counters. Both conditions matched at all 52 tables. No foreign key in the public schema was unvalidated. The restore used normal PostgreSQL constraint creation, which validates existing rows. The larger verification also asserted preserved occupancy, transfer reservation, group holds, exact-bed mapping and import history. No missing or duplicated rows or violations of the checked relationships were observed.

## Reproduction and limits

Use the [benchmark instructions and scripts](../../benchmarks/p13_5/README.md) and [raw measurements and table fingerprints](../../benchmarks/p13_5/results/restore-observations.json). Archive SHA-256 digests identify the measured samples. Fixture generation has time-dependent dates, identifiers and encrypted values, so a new run will produce different hashes. Each source and its own restore should match.

The samples are small, single-host logical restores with no external media store. Sample order, host load from other verification and filesystem caching were uncontrolled. The fixtures differ in roster size and one explicit audit record. The observations do not estimate a reliable size-time relationship or worst-case recovery time. Restore timings exclude detection, infrastructure recovery, key retrieval, off-host transfer, reconciliation and cutover. The proposed production RPO and RTO are in the [disaster recovery plan](../DISASTER_RECOVERY_PLAN.md). The evaluation does not establish production recovery objectives.
