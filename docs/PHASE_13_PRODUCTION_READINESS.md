# Phase 13 production readiness

The integrated CampusDorm baseline is `bba898677746ae97fdca1481e4b10415fb8ccae1`. Each gate requires its own evidence and owner review.

| Milestone | Acceptance gate | Deferred work |
| --- | --- | --- |
| P13.1 Security and production configuration | Audit authentication, authorization, data, HTTP and dependencies. Correct and retest verified high-risk defects. Establish fail-safe production settings and record checks and open risks. | Deployment controls and owner decisions are tracked in the [P13.1 acceptance report](P13_1_SECURITY_CONFIGURATION_ACCEPTANCE.md). |
| P13.2 Functional and accessibility acceptance | Complete role-based browser flows using fictional data, keyboard-only operation, automated scans, screen-reader checks and supported browsers. Verify CDN assets or their approved replacements. | The [P13.2 acceptance report](P13_2_FUNCTIONAL_ACCESSIBILITY_ACCEPTANCE.md) records the verified import correction, outstanding browser and manual accessibility work, and the asset hosting decision. |
| P13.3 Performance, concurrency and database reliability | Establish workload targets and measure latency and database behavior. Verify transaction contention, privilege-change races and recovery under concurrent workloads. | The [P13.3 acceptance report](P13_3_PERFORMANCE_ACCEPTANCE.md) records the roster change, ordinary-planner regression and repeatable research evidence. Production SLOs and capacity targets remain for production-equivalent load verification. |
| P13.4 Operational infrastructure and observability | Supervise import processing and scheduled lifecycle work, enforce shared authentication budgets, and verify private telemetry and health checks. | Local evidence and deployment gates are in the [P13.4 acceptance report](P13_4_OPERATIONAL_RELIABILITY_ACCEPTANCE.md) and the [operations runbook](OPERATIONS_RUNBOOK.md). |
| P13.5 Deployment and disaster recovery | Prepare the Linux deployment package and rehearse release, archive and restoration on isolated synthetic data. The immediate presentation path is local and on demand. | See the [acceptance report](P13_5_DEPLOYMENT_RECOVERY_ACCEPTANCE.md) for measured outcomes, remaining host checks and release boundaries. |
| P13.6 Release acceptance | Reconcile the product and operational roadmap, verify an on-demand synthetic demonstration and issue separate release decisions. | Owner acceptance and host-specific institutional gates are tracked in the [release decision](RELEASE_READINESS_DECISION.md). See the [final evidence](P13_6_FINAL_ACCEPTANCE.md). |


## Demonstration acceptance after P13.6

| Checkpoint | Scope | Evidence |
| --- | --- | --- |
| UAT-D11.1 | Campus-dependent building selection in provisioning, institutional decisions, staff responsibility and administrative allocation | [D11.1 acceptance report](UAT_D11_1_DEPENDENT_SELECTION_ACCEPTANCE.md) |
| UAT-D11.2 | Administrative allocation eligibility explanations and explicit global administrator authorization within the Students step | [D11.2 acceptance report](UAT_D11_2_ALLOCATION_PLACEMENT_ALIGNMENT_ACCEPTANCE.md) |
| UAT-D11.3 | In-app notification feed, unread state, staff and student workflow events, and scheduled operational reminders | [D11.3 acceptance report](UAT_D11_3_NOTIFICATIONS_ACCEPTANCE.md) |
| UAT-D11.4 | Global-administrator audit directory, read-only event details, and transaction-bound business event evidence | [D11.4 acceptance report](UAT_D11_4_AUDIT_LOGS_ACCEPTANCE.md) |
| UAT-D11.5 | Scoped operational reporting, filtered CSV downloads and browser printing | [D11.5 acceptance report](UAT_D11_5_REPORTS_AND_EXPORTS_ACCEPTANCE.md) |
| UAT-D11.6 | Scoped reception queues, reviewed individual and bulk operations, and printable reservation slips | [D11.6 acceptance report](UAT_D11_6_RECEPTION_AND_RESERVATION_SLIPS_ACCEPTANCE.md) |
| UAT-D11.7 | Contextual student dashboard, date-free authorized discovery, booking progress and My Accommodation | [D11.7 acceptance report](UAT_D11_7_STUDENT_ACCOMMODATION_EXPERIENCE_ACCEPTANCE.md) |
| UAT-D11.8 | English and Simplified Chinese localization | Deferred by explicit owner decision for a future release. |
| UAT-D11.9 | CampusDorm visual refinement, inventory generation consistency and integrated product acceptance | [D11.9 evidence and remaining gates](UAT_D11_9_FINAL_VISUAL_AND_INTEGRATED_ACCEPTANCE.md) |
| UAT-D11.9-R | Restore the global administrator accommodation control centre using the owner's superseding structural reference | [D11.9-R administrator dashboard acceptance](UAT_D11_9_R_ADMIN_DASHBOARD_ACCEPTANCE.md) |

## D10 integrated stabilization

D10 completed the local product and stabilization checkpoint. The corrected checkout passed 1,496 PostgreSQL tests and all 40 focused tests. The browser acceptance covered representative pages at six widths, exact reservation persistence and focused keyboard and axe replays. P13.2 remains open for spoken screen-reader verification, broader browser and zoom coverage, saved-password reproduction and the approved deployment asset path. Production release remains gated on Phase 13 evidence and owner review. [D10 acceptance report](UAT_D10_INTEGRATED_PRODUCT_ACCEPTANCE.md)

The D10 regression retained the isolated diagnostic planner settings recorded below. P13.3 subsequently ran with ordinary planner settings.

## P13.2 handoff from V10-R

- Verify external icons and Bootstrap JavaScript, including keyboard operation of dependent components. Complete responsive, contrast, manual keyboard, automated accessibility and screen-reader coverage.
- Exercise populated import updates, historical pair confirmation, commitment conflicts, group consent transitions, rejection, withdrawal, legacy reconciliation, proposal finalization, arrival boundary errors, checkout and final physical movement.
- Retain browser evidence of native no-JavaScript paths and correct feedback, focus restoration and responsive layout on the supported devices.

See [V10-R post-alignment acceptance](V10_POST_ALIGNMENT_ACCEPTANCE.md).

## P13.3 allocation query plans

The D9.4 serial PostgreSQL run with ordinary planner settings stalled in `AllocationWorkflowTests.test_roster_pagination_and_exact_institutional_ids`. A retry reached `test_select_visible_is_bounded_and_modified_rosters_are_rejected` and stalled in the same roster workflow. The affected paths include paginated eligibility, institutional-ID search and selecting the visible roster. The D9 integrated run passed with process-local `jit=off`, `enable_nestloop=off`, and `statement_timeout=120000`. D9.5 reused those verification settings. This evidence concerns the local fixture workload. Production frequency and the underlying query plan remain unmeasured. [D9 acceptance](UAT_D9_BUSINESS_POLICY_AND_TRANSFER_ACCEPTANCE.md)

P13.3 captured ordinary and diagnostic plans across three synthetic hall sizes. It reduced repeated campus and building placement probes while keeping ordinary planner settings and the existing write locks. The [research evaluation](research/CAMPUSDORM_PERFORMANCE_EVALUATION.md) records those measurements and the remaining limits.

The [P13.3 concurrency prerequisite](P13_3_CONCURRENCY_PREREQUISITE.md) records authority serialization and catalog uniqueness. [P13.2-A](P13_2_A_SELF_HOSTED_ASSETS.md) preserves the pinned frontend versions on the local static path. The [operational evaluation](research/CAMPUSDORM_OPERATIONAL_RELIABILITY_EVALUATION.md) supplements the original performance research.

## Historical account activation report

The UAT-S1 investigation did not reproduce the historical report, the regressions passed, and the owner reports no subsequent recurrence. The root cause remains unconfirmed. Reopen on reproducible behavior or new evidence. Final production security acceptance remains a Phase 13 gate. [UAT-S1 incident disposition](UAT_S1_ACCOUNT_ACTIVATION_ACCEPTANCE.md)
