# P13.3 performance acceptance

P13.3-R adds a reproducible PostgreSQL evaluation to the existing performance checkpoint. The baseline is **9781582** on feature/production-readiness. The prior D10 result was 1,496 PostgreSQL tests under diagnostic planner settings. This checkpoint passed **1,497 tests in 600.447 seconds** on PostgreSQL 18.6 with ordinary settings.

## Changes and evidence

Under ordinary planner settings, the legacy roster query underestimated eligibility rows and performed repeated probes through nested placement validity checks. At 900 students one placement index node repeated 2,250 times. The rewritten selector uses the database's enforced nonoverlap to filter the two effective intervals on the same joined record. Effective dates, campus consistency and the eligibility and commitment filters still determine the advisory roster. Final authorization and allocation validation are performed by the existing locked services.

| 900 scoped students, one client | Baseline | Optimized |
| --- | ---: | ---: |
| First-page SELECT, median execution (ms) | 141.56 | 15.10 |
| First authenticated page, median (ms) | 345.51 | 134.84 |
| Last authenticated page, median (ms) | 332.37 | 147.96 |
| Exact-ID authenticated request, median (ms) | 176.22 | 84.51 |
| Median SQL statements per request | 8 | 8 |

The comparison used isolated fictional data across three halls, ordinary planner settings, and repeated warm requests. The diagnostic settings improved the legacy first-page plan on the larger scopes and made its exact-ID SQL slower. The historical multi-minute stall did not recur in the measured synthetic request runs. No schema migration, index or production planner setting changed.

Representative authenticated samples covered campus, building, floor and room details, staff and student directories, campus history, assignment directory and the admin dashboard. On this inventory the details issued 7â€“11 statements, the staff directory six, the assignment directory five and the admin dashboard 24. This replay varied campus history at fixed profile and accommodation counts. It does not establish query growth for larger inventory or populated dashboards. The repository's existing accommodation and profile tests cover scoped detail relationships and bounded query growth. The new roster query-growth test compares a two-result page with a full page in the normal authenticated route.

Allocation, booking and transfer services retain their transaction and locking contracts. The repeated race and injected-failure suite passed 35 runs with zero observed consistency violations. The experiment records expected domain conflicts and invalidations apart from failures. The exact timing of lock waits and private backend memory was outside this instrumentation. The identity import service used 32 statements per row. The placement-filtered student directory warrants further query-plan investigation. Booking and assignment deadline commands already stream candidate IDs and recheck under their service locks. The import processor can resume queued work at row scope. End-to-end scheduling and highly populated worker backlogs were outside the timed workload. No cache was added.

## Verification

- Full PostgreSQL regression, 1,497 passed under ordinary nested-loop and JIT settings, with a benchmark-local 15-second statement timeout and test-only password hashing.
- Focused allocation, booking and transfer regression, 52 passed in 93.309 seconds.
- Repeated exact-bed and controlled rollback scenarios, 35 passed in 89.067 seconds.
- Django system check, migration drift check and Git whitespace check passed.
- Authenticated Chromium workspace smoke on the disposable database verified exact ID search, the next student page and selection bounded to 50 students.

The separate D10 screen-reader, saved-password autofill and deployment asset delivery gates remain open. Proceed to P13.4 operational infrastructure and observability after checkpoint review. Production workload and SLO decisions still need production-equivalent traffic evidence.

See the [reproducible package](../benchmarks/p13_3/README.md), [architecture](research/CAMPUSDORM_SYSTEM_ARCHITECTURE.md), [methodology](research/CAMPUSDORM_EXPERIMENTAL_METHODOLOGY.md), [performance evaluation](research/CAMPUSDORM_PERFORMANCE_EVALUATION.md) and [portfolio case study](research/CAMPUSDORM_PORTFOLIO_CASE_STUDY.md).
