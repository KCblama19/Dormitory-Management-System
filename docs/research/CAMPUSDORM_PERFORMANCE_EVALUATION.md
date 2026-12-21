# CampusDorm performance evaluation

The roster selector change reduced median PostgreSQL first-page execution from **141.6 ms to 15.1 ms** at 900 eligible students. At one client, median authenticated request latency fell from **345.5 ms to 134.8 ms**. The number of SQL statements stayed at eight. Mixed tail and throughput results at four clients limit the capacity conclusion.

The comparison used baseline 9781582 and the selector change published in 4593557.

## Main comparison

Values below use measured samples from the ordinary planner configuration. Each SQL median has three executed plans. Each single-client request median has 15 requests.

| Scoped students | First-page SQL, baseline → optimized (ms) | Authenticated request median, baseline → optimized (ms) | Shared buffer hits, baseline → optimized |
| ---: | ---: | ---: | ---: |
| 110 | 31.57 → 7.23 | 187.05 → 138.58 | 3,512 → 709 |
| 300 | 61.49 → 14.04 | 261.64 → 169.26 | 15,900 → 1,857 |
| 900 | 141.56 → 15.10 | 345.51 → 134.84 | 31,846 → 3,377 |

The 900-student baseline estimated one result row at multiple join stages that produced 900. One placement index node ran 2,250 times in the first ordinary plan. PostgreSQL repeated campus overlap and building competitor checks for students who had only one eligible placement. Median planning time for the same SELECT fell from 12.28 ms to 5.72 ms. The revised selector uses the enforced nonoverlap of dated authoritative placements and evaluates the campus and building intervals on the joined row. It retains status, campus consistency, nationality, gender, and three commitment exclusions. The default plan still chooses nested loops where it estimates they are useful.

The synthetic benchmark reproduced ordinary-planner overhead and severe misestimation, with no request timeouts. It did not reproduce the duration of the historical stalled regression. On the largest scope, the legacy diagnostic variant took 24.59 ms for the first-page SELECT, but 20.99 ms for its exact-ID SELECT versus 2.82 ms under ordinary settings. Global planner changes would trade performance across request shapes. With ordinary settings, the intervention's exact-ID SQL moved from 6.93 to 2.69 ms at 110, 3.70 to 3.92 ms at 300, and 2.82 to 1.71 ms at 900. Median shared reads and temporary writes were zero for the first-page SELECTs. Buffer hits count accesses, and do not estimate process memory.

| Clients at 900 students | Successful requests/s, baseline → optimized | p95 latency, baseline → optimized (ms) | Median latency, baseline → optimized (ms) |
| ---: | ---: | ---: | ---: |
| 1 | 2.93 → 7.38 | 400.55 → 189.03 | 345.51 → 134.84 |
| 2 | 4.58 → 9.24 | 680.72 → 327.76 | 419.84 → 184.20 |
| 4 | 7.86 → 8.84 | 785.64 → 646.03 | 443.46 → 480.46 |

There were 405 measured requests per version and no failed requests in the reported request rounds. The CSV includes means, p99, sample standard deviations, SQL client time and all first-page, last-page and exact-ID cases. PostgreSQL plan execution time covers one SELECT. Django request time includes query planning, multiple SQL calls and application processing. At four clients, the optimized version's throughput did not continue increasing from the two-client value. Closed-loop, shared-host contention is one possible explanation. Attribution would require additional profiling and longer, randomized runs.

Additional 900-student single-client observations include median last-page authenticated request latency of 332.37 → 147.96 ms and exact-ID authenticated request latency of 176.22 → 84.51 ms. Across representative authenticated detail and directory routes the campus, building, floor and room details issued 7–11 statements, staff directory six, assignment directory five and administrator dashboard 24. These observations used fixed profile and accommodation counts while varying campus history, and do not establish query growth for larger populated dashboards. No cache, new index, migration or production planner setting was introduced.

## Allocation, imports and directory history

| Workload | Samples | Median (ms) | Min–max (ms) | SQL statements |
| --- | ---: | ---: | ---: | ---: |
| Automatic, one reservation | 5 | 206.78 | 196.96–224.40 | 174 |
| Recommended, rank and finalize one reservation | 5 | 249.10 | 240.77–298.20 | 173 |
| Manual, finalize one predefined reservation | 5 | 192.19 | 175.60–221.66 | 171 |
| Identity import, 25 rows | 5 | 918.41 | 795.25–1,249.49 | 800 |
| Identity import, 100 rows | 5 | 3,911.74 | 3,357.57–4,129.85 | 3,200 |
| Identity import, 300 rows | 5 | 11,559.24 | 10,958.72–12,815.63 | 9,600 |

All 15 measured allocation samples produced one reservation before fixture rollback. Recommended and Manual preserved the selected bed. All 2,125 measured import rows returned “created” in their fixture transaction. The median batch rates were approximately 27.2, 25.6 and 26.0 rows/s. The 32 statements per row and near-linear growth motivate a per-stage import study. Changing batch transaction or credential semantics would require independent evidence. Method differences reflect the amount and placement of selection work. They do not measure human decision speed or proposal approval latency.

At fixed cardinality of 1,310 profiles, student-directory medians with the building-authorized filter were 827, 736 and 1,530 ms at 1,963, 3,273 and 5,893 ended campus intervals. The page used seven statements throughout. The corresponding campus history directory medians were 110, 98 and 183 ms with six statements. These run medians are nonmonotonic and the validated replay coincided with full regression activity. The slow filtered student directory is a follow-up candidate. Its campus-local current-date logic needs separate plan analysis, particularly around local midnight and cross-campus placement boundaries.

## Contention and controlled failures

| Race, five repeats each | Attempts | ConflictError | Lock-positive polls / polls | Median service call (ms) |
| --- | ---: | ---: | ---: | ---: |
| Two solo requests for one exact bed | 10 | 5 | 15 / 100 | 297.10 |
| Group consent, solo booking and administrative allocation | 15 | 0 | 101 / 194 | 515.04 |
| Two direct transfers for one exact destination | 10 | 5 | 115 / 172 | 496.52 |
| Transfer approval versus allocation | 10 | 5 | 54 / 131 | 392.08 |

In each mixed three-client case, the group was invalidated under the workflow's business rule and assertions verified the disjoint hold and reservation sets. All 20 race runs passed their final-state assertions. Five repetitions each of three induced-failure scenarios verified group booking approval rollback, administrative group allocation rollback and direct transfer rollback. There were zero observed consistency violations and zero unexpected exceptions in these 35 runs. Outcomes describe the exercised interleavings. Integrating the observed lock flags between polls estimated median waits per attempt of 14.9, 46.3, 160.4 and 68.3 ms in table order. The contention CSV includes tail estimates. Polling can miss short waits, and scheduler and sampling overhead affect the estimates. Service wall time spans the transaction and surrounding application work. Exact PostgreSQL transaction and lock durations, private backend memory, and cold disk I/O were not collected.

## Interpretation and limits

A fixed query count can coexist with substantial database cost growth. In this case joins multiplied work inside one SQL statement, and a constrained rewrite reduced that work without new storage or write costs. The directory and import samples flag additional opportunities. Both need a separate comparison with representative enrollment, academic references and queue processing. Booking, transfer, and allocation correctness fixtures are small. They do not establish operational write throughput under realistic mixed load. No production capacity or novelty claim follows from these measurements.

See the [methodology](CAMPUSDORM_EXPERIMENTAL_METHODOLOGY.md) and [reproduction package](../../benchmarks/p13_3/README.md) for sample definitions, raw results, PostgreSQL plans and figures.
