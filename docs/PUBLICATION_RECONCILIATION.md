# Repository publication reconciliation

## Scope and baseline

Reviewed the local CampusDorm implementation and tracked documentation at 01c16af88a3382940ed84e48e3c50f42d23407fd (D11.10). The original active branch was feature/production-readiness and the recorded origin/feature/production-readiness was identical. Both local main and recorded origin/main were bba898677746ae97fdca1481e4b10415fb8ccae1. Live remote verification failed during SSH connection setup, so the reported merge into main could not be independently established. The dedicated local codex/documentation-cleanup branch was created from the available feature checkpoint. No remote changes were made.

At baseline the owner had 19 modified application CSS, JavaScript and template files and eight untracked files (six design/implementation documents, an old profile test transcript and a template include). Their contents were preserved. The documented implementation reference is the committed checkpoint. The owner's pending frontend work requires its own review.

## Deliverables and organization

| File | Reconciliation |
| --- | --- |
| [Root README](../README.md) | Public overview, roles, architecture, setup, demo, testing, research and qualified release status. |
| [Documentation home](README.md) | Entry point to current technical, operational and historical references. |
| [System architecture](SYSTEM_ARCHITECTURE.md) | Current module responsibilities, relationships, access scope, housing workflows, locks, constraints, imports, audit and notices. |
| [Documentation register](DOCUMENTATION_REGISTER.md) | Original tracked documents by status and last committed revision, with links and contextual qualifications. |
| [Demonstration data](DEMONSTRATION_DATA.md) and [accounts](DEMONSTRATION_ACCOUNTS.md) | Generalized workstation-specific setup and replaced a shared fictional password with the provisioning-time choice. |
| [Release decision](RELEASE_READINESS_DECISION.md) | Added the final available full regression qualification. |
| [Project context](PROJECT_CONTEXT.md) | Marked the original handoff historical and converted obsolete source links into historical path references. |
| [Research index](research/CAMPUSDORM_RESEARCH_EVIDENCE_INDEX.md) and [research architecture](research/CAMPUSDORM_SYSTEM_ARCHITECTURE.md) | Added revision and current-reference cross-links while preserving the original research context. |

No files were relocated or deleted. The index approach preserves stable links between phase records, migration notes and research artifacts. Superseded early architecture, design proposals, historical acceptance reports and partly superseded handoff material remain accessible with their original context. Existing operation guides remain supporting references. The owner-provided untracked documents were excluded from the publication changes pending their own review.

## Reconciliation of technical claims

Current descriptions were checked against application models, model constraints, policies, services, management commands, settings, and representative migration and test sources. The architecture records accommodation-first eligibility, continuous dated placements, exact holds, separate approval and occupancy transitions, staff proposal/manager approval boundaries, scoped audit and reports, and durable import execution. The current documentation supersedes older descriptions where these differ. The system uses PostgreSQL and the default test runner now requires a registered isolated target; ordinary manage.py test without dedicated settings is unsuitable. Setup instructions now include generating the required import encryption key and the isolated test settings. The local demonstration command and the historical recovery seed are separate reproducible paths with different fixture data.

## Final regression discrepancy

The D11.10 acceptance report records these results:

| Evidence | Result |
| --- | --- |
| Full PostgreSQL regression, D11.10 working checkpoint based on 74cfc90 and published in 01c16af | 1,562 executed in 1,128.126 seconds; 1,560 passing, one error and one failure. |
| Focused rerun after correcting the missing campus timezone fixture | 32 tests passed in 79.036 seconds. |
| Reported later clean full regression | Unverified. No matching later complete run was located in the available December 20–21 test/regression logs or tracked documentation. |

The error concerned a missing required IANA campus timezone in a dashboard test fixture. The fixture was corrected. The failure concerned the disabled-account badge in a pre-existing owner template edit. That edit and the corresponding test remain preserved.

Evidence was checked against the local logs associated with the [D11.10 acceptance report](UAT_D11_10_BUILDING_OPERATIONS_DASHBOARD_ACCEPTANCE.md). Those logs are outside the repository and have the following SHA-256 fingerprints, which identify the inspected files without republishing raw diagnostic output.

- d1110-final-regression.log — A2898CB498AE3947CD2A4F78A7EDA9C769F35D2A2065016051A8CFEDD53FF508
- d1110-final-focused.log — 8AA5C567181E001AD42C37D5A046CCF4C44C91F0F4E184A8E2313AE03C3D5EC1

The historical environment was an isolated loopback PostgreSQL 18.6 cluster, with test-only MD5 password hashing and fsync disabled on the disposable cluster for the full run. The run included the owner's then-current uncommitted edits. A clean full regression must be tied to an exact reviewed revision and environment before publishing a 1,562-pass claim. No test expectations were changed during publication cleanup.

## Research evidence

P13.3-R compares baseline 9781582 with the selector intervention published in 4593557. P13.4 operational reliability was published in 95eba4d. P13.5 recovery was based on 95eba4d and published in 7815107. The [research index](research/CAMPUSDORM_RESEARCH_EVIDENCE_INDEX.md) gives detailed provenance and reproduction instructions. The P13.3-R raw CSV/JSON and PostgreSQL plans, SVG figures and scripts, P13.4 runner and tabulated observations, and P13.5 runner, raw observations and failure data remain untouched. The performance index already includes both the throughput gain and the increased four-client median latency. These controlled synthetic single-host experiments establish measured observations within their scope. They do not establish institutional capacity or recovery objectives.

## Hygiene and security review

- Tracked filename inventory showed no .env, private-key file, database dump, log, compiled Python bytecode or SQLite database. Template CSV files contain one header line each. Excel templates and benchmark exports are intentional deliverables.
- A tracked-content signature check found no standard private-key block, GitHub classic token signature or AWS access-key signature. Example settings, deployment placeholders, synthetic test credentials and fixture passwords require scope-appropriate interpretation. This limited scan does not establish the absence of all secrets or personal data across Git history.
- The old profile_test_results.txt is untracked, predates the final regression and records 102 tests with 79 errors. It is excluded from the publication changes and left for owner review. The six untracked working documents and include are also excluded.
- The current demo instructions no longer expose a workstation-specific home path or a reusable seed password. The backup guide gives an illustrative Windows PostgreSQL installation directory. Historical incident details retain their evidentiary context.
- The only tracked application raster image found is the CampusDorm icon. Representative screenshots were not selected or added to this publication change because a reviewed screenshot set tied to the current revision and fictional dataset was unavailable.
- No credential values or institutional records were extracted from the private environment or database. No history rewriting or database operations were undertaken.

## Validation and remaining limitations

The Django system check passed with isolated settings. Migration drift reported no changes, but the isolated cluster connection timed out during migration-history checking, so database-history consistency remains unverified. Both provision_demo --help and process_profile_imports --help confirmed the documented command arguments. Installation was reviewed against configuration and installed dependencies; a fresh install and database seed were not executed. The documentation scope does not alter business logic, migrations, tests, dependencies or benchmark files. Existing unstaged owner frontend changes cause two pre-existing trailing-whitespace diagnostics in static/css/workspace.css. The documentation-only whitespace check passed. A local Markdown path and heading-link scan checked 103 tracked and newly authored Markdown files and found zero unresolved links; external URLs were not tested.

The production decision retains the outstanding database-connected Linux deployment, ingress/TLS, worker and scheduler supervision, backup/key retention, monitoring, institutional data policy, manual accessibility coverage and representative capacity objectives. Directory performance under longer placement histories, browser-specific autofill, unresolved historical activation cause and broader language/export verification remain scoped limitations. See [release decision](RELEASE_READINESS_DECISION.md).

## Publication recommendation

Review and accept the documentation cleanup for a local thesis and portfolio demonstration after confirming the actual main branch revision and reviewing pending owner edits. Keep the production hold and the qualified regression claim. Before a public release or a thesis claim of a clean final suite, attach successful full isolated PostgreSQL evidence from the exact intended revision and select consent-free fictional screenshots for publication. Preserve the original benchmark packages. No merge or push has been performed.
