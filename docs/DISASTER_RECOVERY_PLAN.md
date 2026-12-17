# CampusDorm disaster recovery plan

The operator isolates the failed environment and preserves logs and storage. The database administrator confirms the recovery target and grants. The institutional owner selects the recovery point, approves reconciliation and authorizes cutover. For the synthetic on-demand demo the presenter can create a fresh isolated instance using the recorded fixture procedure.

## Proposed policy for owner approval

| Item | Proposed starting point |
| --- | --- |
| Frequency | Daily when handling institutional data, immediately before a release, and after major operator-authorized changes. For synthetic demos, keep a reproducible fixture and a snapshot of any curated demonstration state. |
| Retention | Candidate schedule of 7 daily and 4 weekly copies, plus pre-release archives until release review. No deletion schedule is activated. |
| Off-site storage | One encrypted copy independent of the application host, preferably in a separate account or physical location, with versioning and restricted deletion. |
| Access | Named operator roles with distinct backup and restore privileges. Restrict encryption and application keys to institutional custodians. Record access and rehearse secret escrow recovery. |
| Verification | Verify every archive immediately and after transfer. Restore from off-host storage quarterly and before a major release using a fresh target. |
| RPO and RTO | Propose an RPO of up to 24 hours when daily and off-site copies succeed. Propose an initial 4-hour RTO for a single-host institutional deployment. Validate both on the actual host and align with the owner. |

The current logical archive design has no continuous WAL archiving or point-in-time recovery. Recovery starts at the selected dump snapshot and may lose every change after it, including changes already shown to students. An unavailable or stale off-host copy can extend the loss window. End-to-end recovery includes detection, provisioning, archive download, key recovery, restore, validation, deadline handling and cutover.

## Choose a recovery path

| Incident | Detection and response |
| --- | --- |
| Missing or insecure settings | WSGI and management command startup reject invalid production settings. Inspect the named setting, correct the protected configuration, rerun deployment checks and restart. |
| PostgreSQL unavailable or credentials rejected | Readiness returns 503 with a generic body. Verify identity, network, credentials, privileges and TLS through private operator diagnostics. The worker logs connectivity delays or stops on fatal configuration. |
| Migration failure | Keep ingress and writers closed, inspect the applied-migration ledger and schema. Correct reversible operational issues and rerun. For incompatible data or partial changes, restore separately and reconcile before cutover. |
| Application startup failure | Use service exit and startup logs. If the schema remains compatible, switch web code and matching collected static to the last verified release. Verify readiness and representative workflows. |
| Worker startup failure | Examine service status and classified worker output. Repair configuration, then inspect queue state and choose a targeted retry under the original reviewed authority. Preserve completed row outcomes. |
| Missed maintenance | Inspect timer history and latest service exit. Run the required one-off maintenance commands under a supervised identity. Review elapsed deadlines and outcomes before reopening writes. |
| Missing static files | Asset gate or HTTP smoke detects missing files. Repeat collection into a new release-specific tree, verify manifest and SRI, then switch to it. |
| Missing, incomplete or corrupted archive | Verification or manifest fails. Quarantine the damaged copy and fetch the last independently verified archive. Recalculate the loss window. |
| Interrupted restore | Stop cutover, confirm target state and isolate it. Retry into a new target after diagnosing the failure. Review any uncertain commit with the database operator. |
| Key loss or suspected exposure | Protect remaining evidence, recover keys through custodians, and verify restored credential access. If the encryption key is unavailable, reconcile and reissue through institutional authorization. Rotate exposed credentials and review active sessions through approved procedures. |

Application-only rollback switches the matching code/static release after verifying schema and worker compatibility. A database-compatible rollback may also require specific reviewed, reversible migration operations. Backup-based recovery builds a separate target and may lose changes since its snapshot. Ambiguous operations, lost encryption keys, incompatible schema and cross-environment data require manual reconciliation. Record the selected recovery point and communicate its effect before returning service. Follow the [backup and restore runbook](BACKUP_AND_RESTORE_RUNBOOK.md).
