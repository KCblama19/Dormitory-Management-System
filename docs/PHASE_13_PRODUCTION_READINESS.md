# Phase 13 production readiness

The integrated CampusDorm baseline is `bba898677746ae97fdca1481e4b10415fb8ccae1`. Each gate requires its own evidence and owner review.

| Milestone | Acceptance gate | Deferred work |
| --- | --- | --- |
| P13.1 Security and production configuration | Audit authentication, authorization, data, HTTP and dependencies. Correct and retest verified high-risk defects. Establish fail-safe production settings and record checks and open risks. | Deployment controls and owner decisions are tracked in the [P13.1 acceptance report](P13_1_SECURITY_CONFIGURATION_ACCEPTANCE.md). |
| P13.2 Functional and accessibility acceptance | Complete role-based browser flows using fictional data, keyboard-only operation, automated scans, screen-reader checks and supported browsers. Verify CDN assets or their approved replacements. | The [P13.2 acceptance report](P13_2_FUNCTIONAL_ACCESSIBILITY_ACCEPTANCE.md) records the verified import correction, outstanding browser and manual accessibility work, and the asset hosting decision. |
| P13.3 Performance, concurrency and database reliability | Establish workload targets and measure latency and database behavior. Verify transaction contention, privilege-change races and recovery under concurrent workloads. | Set workload and capacity targets and exercise query and lock behavior. |
| P13.4 Operational infrastructure and observability | Choose topology, configure TLS and network boundaries, verify throttling across workers, and demonstrate actionable private telemetry and operational job health. | Validate host, proxy, upload, logging, cleanup and alerting contracts. |
| P13.5 Deployment and disaster recovery | Rehearse release, schema upgrade, rollback and restoration with approved recovery objectives and documented operator roles. | Verify backup restore, secret rotation and rollback runbooks on a separate environment. |
| P13.6 Release acceptance | Review prior gates, resolve release blockers, and obtain owner sign-off against the deployed release candidate. | Production readiness decision. |

## P13.2 handoff from V10-R

- Verify external icons and Bootstrap JavaScript, including keyboard operation of dependent components. Complete responsive, contrast, manual keyboard, automated accessibility and screen-reader coverage.
- Exercise populated import updates, historical pair confirmation, commitment conflicts, group consent transitions, rejection, withdrawal, legacy reconciliation, proposal finalization, arrival boundary errors, checkout and final physical movement.
- Retain browser evidence of native no-JavaScript paths and correct feedback, focus restoration and responsive layout on the supported devices.

See [V10-R post-alignment acceptance](V10_POST_ALIGNMENT_ACCEPTANCE.md).

## Historical account activation report

The UAT-S1 investigation did not reproduce the historical report, the regressions passed, and the owner reports no subsequent recurrence. The root cause remains unconfirmed. Reopen on reproducible behavior or new evidence. Final production security acceptance remains a Phase 13 gate. [UAT-S1 incident disposition](UAT_S1_ACCOUNT_ACTIVATION_ACCEPTANCE.md)
