# UAT-D9.3 administrative bulk transfers

Baseline `9e7023384d71663111ed5858434d5d2f6d11278f` on `feature/production-readiness`.

## Architecture

The batch records the shared schedule, reason, selection method and decision actors. Each participant uses the existing individual transfer record and its exact source and destination. A nullable parent link preserves standalone transfers and keeps reservation, cancellation, expiration and physical completion in the existing lifecycle. A pending batch is decided as a whole. After authorization each individual transfer proceeds independently, and the batch shows progress derived from those records.

Batch review validates every source and destination against the existing transfer eligibility and placement rules. The service takes all student locks first, then each accommodation tier in primary-key order and then the assignment and transfer rows. Batch approval takes the parent lock after the individual transfer rows. The resource order is shared with individual transfers, and confirmation revalidates the exact reviewed roster, destination mapping and placement evidence. Creation and approval run in bounded transactions with no locks held between review and confirmation.

## Verification

- The focused PostgreSQL run passed 77 tests in 84.928 seconds, including prior transfer and booking migration replays. It exercised a 30-occupant batch, staff proposal and manager review, global cross-campus authority, invalid scope and commitments, rollback of a later reservation failure, independent completion and cancellation, and concurrent bulk/individual operations.
- Authenticated Chrome compared the transfer queue and captured the new workspace and review at 1440, 1280, 1024, 768, 390 and 320 CSS pixels. It confirmed visible keyboard focus, server-issued progress, and a contained viewport. With application scripts blocked, staff selected all filtered occupants in a room, received duplicate-bed validation, previewed a recommendation and submitted the reviewed mapping. A manager authorized the exact batch. PostgreSQL confirmed both exact destination reservations, both occupied source beds, unchanged placement, and inherited grace snapshots.
- Django system and migration drift checks and Git whitespace checks passed. The complete serial PostgreSQL regression passed all 1,480 tests in 298.952 seconds using process-local MD5 test hashing. This run includes the additional stale batch mapping check and verifies that the historical transfer replay initializes the parent link to null.

Screenshots and viewport measurements are under `C:/Users/abrah/.codex/visualizations/2026/12/16/01a27d28-a429-7730-9375-41f50b86bedf/d9-3/screenshots/`. Owner visual acceptance and screen-reader testing remain pending.
