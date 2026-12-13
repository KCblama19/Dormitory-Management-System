# UAT-D1 design foundation acceptance

## Environment and earlier checkpoints

Disk availability recovered after the interrupted UAT-S1 attempt. All database work ran on dedicated loopback PostgreSQL 18.6 clusters with fixture credentials and the cluster data directory verified before use. Django 5.2.13 and psycopg 3.3.9 used temporary test-only MD5 hashing. The configured original, rehearsal and UAT databases were untouched. Repository dependencies, production settings, and database schema did not change.

- [UAT-S1 acceptance](UAT_S1_ACCOUNT_ACTIVATION_ACCEPTANCE.md) records the 182-test run and fresh Chrome evidence. Local commit `a0674f536f63c6864361d5b36024c45074820ead`. Fresh fixtures did not reproduce the wrong-account activation. The historical incident remains open and its root cause is unknown.
- [UAT-09.3 acceptance](UAT_09_3_RESERVATION_CANCELLATION_ACCEPTANCE.md) records 28 passing lifecycle tests and a browser cancellation that released the bed and preserved institutional placement. Local commit `549bc24a973f6c12e335999bfbf0ededf04147a2`. Product-owner manual acceptance remains pending.
- [UAT-D0 baseline](UAT_D0_DESIGN_BASELINE.md) inventories existing components and records the pre-change screenshots. Local commit `a3a5124a619ba74d4af085e6213b25104a758d4f`. The requested local `PRODUCT_UI_UX_STANDARD.md` was absent. The supplied CampusDorm design specification and checked-in frontend guide informed the changes.

## D1 changes

| Files | Change |
| --- | --- |
| `static/css/components.css`, `static/css/public.css` | Compact existing section spacing and status pills. Align narrow form grids to their panel or drawer width. Preserve word wrapping, table scroll bounds, and visible link focus. Connect the responsive workflow markers and reduce space above the claim form. |
| `templates/includes/form_field.html` | Place inline errors and help below single controls so adjoining fields align. Preserve labelled fieldsets and Django-generated help and error references. |
| `templates/includes/workflow_progress.html` | Remove the redundant progress bar where the step list already communicates progress. The separate compact import indicator remains in use. |
| `apps/accounts/forms/claim_forms.py` | Give the native birth-date control ISO formatting and a server-date maximum. The existing server validation remains authoritative. |
| `apps/bookings/views.py`, `templates/bookings/includes/booking_summary.html`, `templates/accommodation/form.html` | Correct verified Unicode corruption in generated building labels and rendered booking and accommodation separators. |
| `apps/bookings/tests.py` | Verify that a Chinese campus name round-trips through PostgreSQL and renders with the correct separators in the staff building chooser. |

## Browser evidence

Fresh headless Chrome 158 exercised claim verification and logout, the native sign-in form with application JavaScript blocked, and authenticated reservation cancellation. The D1 run verified the native birth-date maximum, alignment of paired allocation fields at 1280 CSS pixels, keyboard open and Escape on the building chooser, and Escape with focus return from the bed drawer at 390 CSS pixels.

Five screens were captured before and after at 1440, 1280, 1024, 768, 390 and 320 CSS pixels. The screens were account activation, allocation with a building selected, assignments, students, and booking review building selection. Each run also captured the reserved assignment detail at 1440. The after set includes the mobile bed drawer. All 32 after captures reported zero horizontal page and form-grid overflow. Responsive tables retain their own scroll regions. The browser used the app's exact pinned Bootstrap CSS, icons and bundle through a temporary localhost cache.

The 31 before and 32 after PNGs are in the task visualization directory `uat-d`, with names such as `before-allocation-1280.png`, `after-allocation-1280.png`, `before-claim-320.png` and `after-claim-320.png`. Browser verification used fictional data. It did not cover saved-password behavior, other browser engines, screen readers, or touch hardware.

## Terminal verification

- Django `check` and `makemigrations --check --dry-run` exited 0, with no system-check issues and no detected migration changes. `git diff --check` exited 0.
- The D1 focused PostgreSQL run passed all 161 tests in 45.089 seconds. It selected `apps.core.tests`, `apps.accounts.tests`, `apps.accommodations.tests`, `apps.assignments.tests.AllocationWorkflowTests` and `apps.bookings.tests.BookingWorkflowTests` using `manage.py test --noinput`.
- The full `manage.py test --noinput` PostgreSQL regression passed all 1,444 tests in 300.330 seconds, including existing migration and rollback coverage.

## Remaining review

The original activation incident and owner UAT-09.3 acceptance remain open. The reported allocation overlap did not reproduce with the baseline fixture. The reproduced field misalignment was corrected and verified in Chrome. Production readiness and the earlier deployment and accessibility gates remain separate. The next checkpoint is owner review of D1 before starting UAT-D2.

The pre-existing landing-page edit, milestone and design briefs, and test-results file were kept outside the checkpoint commits. All four checkpoint commits are local.
