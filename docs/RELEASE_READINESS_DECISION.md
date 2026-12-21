# CampusDorm release readiness decision

## Local demonstration

The documented release scope is an on-demand local demonstration using synthetic PostgreSQL data. Verified historical evidence supports representative four-role workflows, research reproduction and recovery rehearsal within the [testing evidence](TESTING.md). The [demonstration guide](DEMONSTRATION_GUIDE.md) describes how to provision and use fresh fictional data.

Before a presentation, check the fixture's time-relative booking windows and representative role workflows on the presentation machine. Research results and their limitations are documented in the [research evidence index](research/CAMPUSDORM_RESEARCH_EVIDENCE_INDEX.md).

## Institutional production deployment

**Hold.** Institutional operation requires verified ingress, database and scheduled work on the selected host, operational and data-protection decisions, and outstanding accessibility verification. P13.5 establishes an isolated deployment and recovery rehearsal and an authenticated Windows database-connected path. Linux evidence covers ingress and a database-refused readiness probe. ARM64 evidence covers package metadata.

| Outstanding item | Classification | Closure evidence |
| --- | --- | --- |
| Production host and capacity objectives | Institutional production release blocker | Select host and workload targets. Run host-equivalent traffic, including mixed role and import activity, with documented error and latency thresholds. |
| Database-connected Linux deployment | Institutional production release blocker | Verify healthy readiness and authenticated workflows through the installed Nginx, Gunicorn and PostgreSQL topology. Verify grants, database TLS where applicable, actual systemd worker/timer operation, restart and timer catch-up. |
| Domain, HTTPS and host-specific controls | Institutional production release blocker | Verify DNS, trusted certificate and renewal, exact origins and proxy trust, firewall and private media isolation, protected runtime secrets and deployment identities. |
| Backup storage, key escrow, recovery and retention | Institutional policy decision | Approve recovery objectives, encrypted off-host storage and retention, protected keys and restoration ownership. Rehearse retrieval and cutover on the selected topology. |
| Monitoring and alerting | Institutional production release blocker | Configure and exercise readiness, elevated errors, queue age and worker health, maintenance failures, backup failures and storage alerts with a named responder. |
| Manual screen reader and applicable accessibility acceptance | Institutional production release blocker | Complete spoken verification in agreed configurations and resolve observed failures. Record additional browser, zoom, high-contrast and touch coverage separately. |
| Institutional data protection and operating policies | Institutional policy decision | Approve access review, data collection and retention, privacy, incident handling, account recovery and operator responsibilities. |
| ARM64 runtime | Conditional deployment requirement | If ARM hosting is selected, run the pinned application and native dependencies, migrations, worker, scheduler and database-connected smoke on that architecture. |
| Independent booking-period enable/disable | Institutional policy decision | Define whether and how an independent pause affects invitations, pending requests and existing holds. The current availability is schedule-derived. |
| Authorized-building directory performance | Nonblocking limitation and deferred performance study | Profile representative histories and load around campus-local date boundaries. Review against agreed targets. |
| Saved-password browser autofill | Nonblocking verification limitation | Rehearse with a dedicated browser profile and saved fictional credentials. Report observed behavior by browser configuration. |
| Historic activation report | Nonblocking limitation | The historical activation issue was not reproduced and no recurrence was reported. Its root cause remains unconfirmed; new reproducible evidence would support investigation. |
| Full Chinese interface and broader copy, long-value and export coverage | Deferred enhancement or partial verification | Scope and verify for the institution's actual language and presentation needs. |

## Current verification boundary

The final engineering evidence does not establish a clean full regression on the publication revision. At D11.10, 1,562 tests executed with one error and one failure, followed by a successful 32-test focused rerun. Earlier passing regressions and historical experiment results retain their original revisions. See [testing and verification](TESTING.md#historical-verification-results).
