# CampusDorm release readiness decision

## A. Thesis and portfolio demonstration

**Engineering recommendation: accept for owner rehearsal and sign-off on the local, on-demand path.** The walkthrough uses synthetic PostgreSQL data and the checked-in seed. It supports a local thesis defense, supervisor screen share, technical portfolio presentation and reproduction of the research experiments. Evidence and runtime limits are in the [P13.6 acceptance report](P13_6_FINAL_ACCEPTANCE.md). Follow the [demonstration guide](DEMONSTRATION_GUIDE.md) to rehearse the exact presentation order and refresh the time-relative fixture.

The owner should approve the representative role workflows on the presentation machine, verify the presentation day's booking window and prepare the offline figures and screenshots. Use the technical claims and experimental limits in the [research evidence index](research/CAMPUSDORM_RESEARCH_EVIDENCE_INDEX.md).

## B. Institutional production deployment

**Hold.** Institutional operation requires verified ingress, database and scheduled work on the selected host, operational and data-protection decisions, and outstanding accessibility verification. P13.5 establishes an isolated deployment and recovery rehearsal and an authenticated Windows database-connected path. Linux evidence covers ingress and a database-refused readiness probe. ARM64 evidence covers package metadata.

| Outstanding item | Classification | Closure evidence |
| --- | --- | --- |
| Production host and capacity objectives | Institutional production release blocker | Select host and workload targets. Run host-equivalent traffic, including mixed role and import activity, with documented error and latency thresholds. |
| Database-connected Linux deployment | Institutional production release blocker | Verify healthy readiness and authenticated workflows through the installed Nginx, Gunicorn and PostgreSQL topology. Verify grants, database TLS where applicable, actual systemd worker/timer operation, restart and timer catch-up. |
| Domain, HTTPS and host-specific controls | Institutional production release blocker | Verify DNS, trusted certificate and renewal, exact origins and proxy trust, firewall and private media isolation, protected runtime secrets and deployment identities. |
| Backup storage, key escrow, recovery and retention | Owner policy decision required for institutional release | Approve recovery objectives, encrypted off-host storage and retention, protected keys and restoration ownership. Rehearse retrieval and cutover on the selected topology. |
| Monitoring and alerting | Institutional production release blocker | Configure and exercise readiness, elevated errors, queue age and worker health, maintenance failures, backup failures and storage alerts with a named responder. |
| Manual screen reader and applicable accessibility acceptance | Institutional production release blocker | Complete spoken verification in agreed configurations and resolve observed failures. Record additional browser, zoom, high-contrast and touch coverage separately. |
| Institutional data protection and operating policies | Owner policy decision required for institutional release | Approve access review, data collection and retention, privacy, incident handling, account recovery and operator responsibilities. |
| ARM64 runtime | Conditional deployment requirement | If ARM hosting is selected, run the pinned application and native dependencies, migrations, worker, scheduler and database-connected smoke on that architecture. |
| Independent booking-period enable/disable | Owner policy decision | Define whether and how an independent pause affects invitations, pending requests and existing holds. The current availability is schedule-derived. |
| Authorized-building directory performance | Nonblocking limitation and deferred performance study | Profile representative histories and load around campus-local date boundaries. Review against agreed targets. |
| Saved-password browser autofill | Nonblocking verification limitation | Rehearse with a dedicated browser profile and saved fictional credentials. Report observed behavior by browser configuration. |
| Historic activation report | Nonblocking limitation | UAT-S1 closed the historical investigation after no reproduction and no reported recurrence. Root cause remains unconfirmed. Reopen on reproducible behavior or new evidence. |
| Full Chinese interface and broader copy, long-value and export coverage | Deferred enhancement or partial verification | Scope and verify for the institution's actual language and presentation needs. |

Owner sign-off is pending. The final engineering checkpoint concludes with local evidence and owner review.

## Publication checkpoint update

At implementation revision 01c16af88a3382940ed84e48e3c50f42d23407fd, the D11.10 acceptance report records 1,562 tests executed, 1,560 passing, one error and one failure; a focused rerun passed 32 tests after correcting the dashboard fixture. A later clean full regression is unverified. The local demonstration recommendation remains subject to owner rehearsal and the institutional production hold remains in effect. See [publication reconciliation](PUBLICATION_RECONCILIATION.md).
