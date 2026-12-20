# UAT-D9 business policy and transfer acceptance

Branch `feature/production-readiness`. The starting checkpoint was UAT-D8 at `5768c2b68271f96f471ffaf0cf559569b9d07bae`. The final implementation checkpoint is `4a4231ad61f074f48298be0f80a27e38afd56e63`.

## Checkpoints

| Checkpoint | Status | Local commit | Focused PostgreSQL tests | Full PostgreSQL regression |
| --- | --- | --- | --- | --- |
| [D9.1 Campus grace periods](UAT_D9_1_CAMPUS_GRACE_PERIOD_ACCEPTANCE.md) | Passed | `c42dbd899a7f2b92f7b31330dd228977d7d26400` | 145 passed, plus 1 campus settings test | 1,467 passed |
| [D9.2 Direct individual transfers](UAT_D9_2_DIRECT_TRANSFER_ACCEPTANCE.md) | Passed | `9e7023384d71663111ed5858434d5d2f6d11278f` | 63 passed | 1,471 passed |
| [D9.3 Administrative bulk transfers](UAT_D9_3_BULK_TRANSFER_ACCEPTANCE.md) | Passed | `b9995425ea632611332c9432a1937978034d9d60` | 77 passed | 1,480 passed |
| [D9.4 Roommate group transfers](UAT_D9_4_GROUP_TRANSFER_ACCEPTANCE.md) | Passed | `4a4231ad61f074f48298be0f80a27e38afd56e63` | 123 passed | 1,491 passed |

The final integrated PostgreSQL regression from the committed D9.4 implementation passed all 1,491 tests in 334.844 seconds. Django's system check and migration drift check passed. The serial disposable run used process-local MD5 hashing, JIT disabled, nested-loop joins discouraged, and a two-minute statement timeout. These planner settings addressed unusually slow allocation roster queries during earlier attempts. The final log is in `final-regression.log` in the evidence directory.

## Policy and schema

- Campus defaults start at zero and are managed by global administrators. Booking and allocation reviewers can leave the grace period blank to use that default or enter a nonnegative override, including zero. The reviewed effective value is saved with the proposal or reservation. Signed reviews and a campus lock prevent a changed default from silently altering the reviewed commitment. Deadlines still include the full final campus-local day. Migration `accommodations.0004` adds the campus setting.
- Students request individual moves in their own building and building staff propose moves within scope. Managers may directly authorize moves in their building. Global administrators may authorize eligible cross-building and cross-campus moves using the existing placement checks. The service reserves the exact destination atomically. Occupancy and any coordinated placement change occur at explicit physical completion. Destination reservations inherit source grace.
- Migration `assignments.0005` adds the batch parent and a nullable link on the existing transfer record. Bulk requests use distinct source assignments and destination beds with Automatic, Recommended or Manual selection. The signed review binds the exact roster and mapping. Approval locks all affected resources in deterministic order and reserves the entire batch together. Progress, physical moves, cancellation and expiration come from each individual transfer.
- Migration `assignments.0006` adds the roommate group type and scoped consent records. Administrative groups share the batch and transfer lifecycle, and their destinations must fit in one room. A student organizer uses their existing roommate group within their building. Each student accepts their own invitation for the exact plan. Unanimity opens the review, approval reserves every listed bed, and each physical move is confirmed independently.

## Verification and evidence

- The PostgreSQL runs covered deterministic contention between bulk and individual operations, competing direct reservations, concurrent consent and conflicting transfers, later-reservation rollback, and stale schedule, mapping and consent checks. The D9.1 two-connection check observed a campus lock wait followed by stale review rejection. Migration replays preserved existing transfer and reservation history.
- Browser and database checks used fictional records in disposable PostgreSQL databases. Chrome sampled the applicable student, staff, manager and administrator paths at 1440, 1280, 1024, 768, 390 and 320 CSS pixels. Evidence includes native form submissions with application scripts blocked, visible focus, drawer focus return, validation, filtered queue return, and exact-bed outcomes.
- Administrative allocation, individual and group booking, and bulk import use the same ordered progress component as account claim. Desktop workspaces place the vertical rail beside content. Narrow screens show the compact marker and connector layout. Transfer review reuses the same component.
- Screenshot directories below are relative to `C:/Users/abrah/.codex/visualizations/2026/12/16/01a27d28-a429-7730-9375-41f50b86bedf/`.

  | Checkpoint | Screenshots and measurements |
  | --- | --- |
  | D9.1 | `screenshots/` |
  | D9.2 | `d9-2/screenshots/` |
  | D9.3 | `d9-3/screenshots/` |
  | D9.4 | `d9-4/screenshots/` |

## Local handoff

The owner's pre-existing landing-page edit and seven untracked files remain in the working tree. The untracked files are the CampusDorm design spec, three implementation briefs, the account activation brief, the product UI standard, and `profile_test_results.txt`. The checkpoint commits are local.

The disposable environment used process-local settings. For normal development, activate the existing virtual environment and run `python manage.py check` and `python manage.py runserver` from the repository root with the existing `.env` and configured PostgreSQL service. The D9 work left the owner's database and `.env` untouched. The historical activation incident remains unconfirmed and unreproduced. [Development startup](../README.md) · [Activation disposition](UAT_S1_ACCOUNT_ACTIVATION_ACCEPTANCE.md)

Owner visual acceptance and screen-reader verification remain open. UAT-D10 is the next integrated functional, visual and accessibility gate. The remaining Phase 13 work follows the existing readiness roadmap. [Phase 13 roadmap](PHASE_13_PRODUCTION_READINESS.md)
