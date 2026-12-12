# Accommodation alignment migration

## Annual academic record review

Run `python manage.py check_placement_history --report <new-private-file>` before changing operational constraints. PostgreSQL supplies a repeatable-read snapshot. The command works on both sides of the additive review migration. Store the output privately. It contains institutional record keys. Each case includes the student key, both original records, relationship, academic years, effective dates, statuses and overlap assessment.

The configured database returned three pairs, two with the same campus and one with the same program. Matching relationships are candidates for continuity. Confirm against institutional records. When programs or campuses differ, investigate the actual transition and preserve both histories.

Migration profiles.0010_reviewed_annual_history creates the decision ledger without writing to existing academic rows. After applying it in a disposable copy, a global administrator can open **Campus placements → Review annual records**, enter the IDs from the report, inspect the source and annual row, supply evidence and confirm. The service locks the student and both records, verifies the preview, and records the reviewer, reason and complete original row values. Repeat confirmation of the same reviewed pair is idempotent. Conflicting relationships require a separate documented decision.

Re-run preflight after recording decisions. Acknowledged annual rows are excluded from the overlap count. Keep backups of both source records and the decision ledger. Reversing 0010 after decisions have been recorded drops the ledger. Use a verified database backup for restoration. No decision or migration was applied to the configured application database.

## A1 cutover

1. Verify backups and rehearse on an isolated copy. Preflight supports the original schema, the review ledger at profiles.0010–0012 and the direct history references from profiles.0013 onward.
2. Stop at profiles.0013 for review. The earlier application preflight identified two matching-campus pairs and one matching-program pair. Each still requires an explicit institutional decision. Keep ambiguous relationships open for investigation.
3. Apply profiles.0014 only after validating the decisions and references. It backfills a missing direct link from an existing authenticated decision, aborts on conflicting references or unresolved intervals, and adds continuous primary enrollment uniqueness and PostgreSQL exclusion constraints. The deployment database needs `btree_gist`.
4. Apply profiles.0015 for program-change history and profiles.0016 to remove annual campus uniqueness. Run the read-only preflight again and verify new building authorizations separately.

Read-only migration metadata confirmed that profiles.0013–0016 are unapplied on the configured application database. A fresh disposable PostgreSQL database migrated through 0016. The synthetic 0013-to-0014 replay verified safe link backfill and rejection of a wrong-record link. No historical decisions were inferred or applied to the application database.
