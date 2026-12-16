# CampusDorm portfolio case study

CampusDorm coordinates student housing decisions in a modular Django monolith backed by PostgreSQL. Booking, allocation and transfer services may target the same bed. They must preserve permissions, exact-bed commitments and lifecycle state under concurrent access. The allocation workspace also has to find and paginate eligible students before a decision can be made.

The earlier regression sometimes stalled around allocation roster pagination and visible selection under ordinary planner settings. I generated fictional student identities, effective placements and accommodation inventory in an isolated PostgreSQL instance and captured executed plans for the normal request shapes. At 900 eligible students the old first-page query performed thousands of repeated placement probes. The estimated cardinality of several joins was one row even when they produced 900 rows.

The existing database already rejects authoritative placement overlaps. I rewrote the advisory roster predicate as an effective-interval check on one joined placement, preserving campus, identity, eligibility and commitment filters. Existing locking and authoritative service-side validation still govern writes. The intervention required no index or migration.

At 900 scoped students, median SQL execution for the first-page SELECT fell from 141.6 ms to 15.1 ms. With one client, median authenticated Django request latency fell from 345.5 ms to 134.8 ms. Each version made eight SQL statements per request. At four clients, throughput rose from 7.86 to 8.84 successful requests per second while median request latency increased from 443.5 to 480.5 ms. This mixed result makes limits under higher load visible.

The experimental material includes fixture and workload scripts, raw repeated samples, execution plans, CSV summaries, figures, and checks of exact booking and transfer outcomes. The results characterize a synthetic workload on a single Windows workstation. Application-level request timing excludes networking and browser rendering, and the study does not establish a production capacity target. See [performance evaluation](CAMPUSDORM_PERFORMANCE_EVALUATION.md).
