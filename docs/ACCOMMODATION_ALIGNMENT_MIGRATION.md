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

## A2 cutover

After the A1 cutover requirements above, apply `bookings.0002_exact_bed_booking`. It adds a nullable protected academic year on each period and a nullable protected selected bed on each participant. The academic year reference depends on the table introduced in `profiles.0001`. A booking cannot record the same selected bed twice. The migration makes no data changes and retains the original period, approval, hold and assignment relations.

- Run `python manage.py check_booking_reconciliation` on an authorized database before and after migration. The read-only command works from `bookings.0001` and reports aggregate counts for unclassified periods and unresolved legacy bookings. Review any open approvals without holds or with mismatched holds, saved proposals, or participants against institutional evidence before proceeding. No A2 preflight was run against actual historical records in this session.
- Classify earlier periods explicitly in Booking periods after verifying the intake year. Report unclassified history until then. Admission to a period depends on its campus-local opening and closing instants. Year changes do not alter availability, existing holds or reservations. Edits do not recalculate recorded invitation deadlines or hold TTLs. Final group consent must also pass the current period window check.
- Legacy open bookings without student selections need cancellation and a fresh exact-bed application, including fresh group consent. The organizer can withdraw, or a scoped manager or global administrator can cancel through the record. Held beds on older records remain evidence of the previous workflow.
- In **Legacy reconciliation**, a scoped manager or global administrator can review a recorded approval and confirm the exact eligible held mapping using the existing confirmation routes, or cancel with a reason. Earlier solo approvals without a saved proposal use the existing preparation route to review the held bed before confirmation. The service compares holds, participants and saved proposals under locks. Preserve the original approval and stop for explicit investigation when the records cannot support a safe operation. Existing expiry handling still applies.
- The configured application database has not been migrated. The three A1 placement cases remain unresolved. Reversing the booking migration after use drops saved selection and reporting links, so retain a verified backup.

## A3 cutover

A3 has no schema or data migration. Earlier building strategy values remain stored for history. The operational building forms and administrative allocations no longer use that setting. Each new administrative request records the chosen method. Saved proposal actions, A2 exact booking fulfillment and legacy reconciliation continue to use their original request and booking evidence.

The booking replay and Profiles rollback tests confirmed that the earlier migration dependency graph remains compatible. The configured application database was left at its original migration state. The three A1 historical placement cases, unclassified booking periods and unresolved legacy bookings still require authorized institutional review before cutover.

## A4 cutover

Apply `assignments.0004_coordinated_transfer_placement` after the earlier cutover gates. It adds a transfer-specific plan and an optional protected academic-year reference. Existing transfer rows carry empty plans and continue through their original effective-placement workflow. The migration depends on `profiles.0001`, which introduced AcademicYear. Disposable PostgreSQL replay verified the legacy row survives reversal and forward application, and the Profiles rollback to `0013` leaves the transfer migration applied.

A coordinated plan records the reviewed placement identities and versions, exact destination and date. Approval reserves the destination. Physical completion applies any required half-open placement intervals and closes and opens the two physical stays in one transaction. A same-campus move keeps its campus record. A cross-campus move records the selected year and leaves the separate institutional arrival field for explicit evidence.

The date-only model requires a transition date after the source interval starts. A cross-campus transition requires the campuses to share the same local calendar date at completion. Resolve scheduled or conflicting placements first. An already effective destination authorization can be reused after revalidation. A blocked completion leaves the source and destination records available for explicit resolution. Reversing A4 removes the saved plan and year reference, so back up this evidence and resolve open coordinated transfers before any rollback.

All A4 rehearsals used fictional data on disposable databases. The three A1 historical placement decisions, unclassified booking periods and unresolved legacy bookings still require authorized cutover review.

## A5.1 cutover

Apply `profiles.0017_optional_campus_placement_academic_year` before enabling unclassified campus placements. The migration drops the placement column's `NOT NULL` constraint and retains the protected foreign key and campus interval constraints. Existing year references and recorded decisions remain in place. Once unclassified placements exist, an old-schema rollback requires an explicit data decision. [A5 architecture](A5_ACCOMMODATION_FIRST_ARCHITECTURE.md)
