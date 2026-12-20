# UAT-D9.1 campus check-in grace and workflow progress

Baseline `5768c2b68271f96f471ffaf0cf559569b9d07bae` on `feature/production-readiness`.

## Grace period

- The campus create and edit forms use the existing global administrator policy. Migration `accommodations.0004_campus_default_check_in_grace_period` adds a nonnegative default of zero to each campus.
- A blank grace override uses the campus default. An explicit zero means zero extra days. Review shows the effective days and the final permitted campus-local check-in day. The signed confirmation covers the schedule and the applicable default. Booking and allocation services verify the reviewed default under the existing shared campus lock before writing a new proposal or reservation.
- Saved allocation proposals and reservations retain their effective grace period. Legacy booking proposals use their existing saved schedule. Transfer reservations continue to inherit the source assignment's grace snapshot. The existing campus-local check-in and expiration services use the inclusive final day.

## Workflow progress

The authenticated allocation, individual booking, group booking, and bulk import workflows use the account claim component. On desktop the progress card uses the same alongside-content vertical rail as account claim. On narrow screens the same ordered steps and current-step state form a compact horizontal rail. Account claim keeps its existing presentation.

## Verification

- The serial PostgreSQL focused suite passed 145 tests across accommodation, assignments, bookings, and the integrated profile import workflow in 189.952 seconds. The campus settings test passed separately after fixture correction. Focused coverage includes current transfer and booking contention and prior migration rollback tests.
- A PostgreSQL copy of the browser fixture database successfully rolled back and reapplied the campus migration. The reapply initialized existing campuses to zero. All three exact reservation rows, approval records, booked bed IDs, hold closures and captured grace values of 0, 3 and 3 survived the round trip.
- An independent PostgreSQL connection attempted allocation with a reviewed zero-day default while a campus update held the row lock. PostgreSQL reported the lock wait. After the update committed, allocation rejected the stale review and left the reservation count unchanged.
- Authenticated Chrome captured before-and-after views at 1440, 1280, 1024, 768, 390 and 320 CSS pixels. The after run checked document width and workflow current step on account claim, allocation, individual and group booking discovery, and student and staff import. Separate captures show campus editing, the booking decision and the reviewed schedules.
- Building staff completed automatic allocation, and a building manager completed booking approval, with application scripts blocked. The drawer run verified Enter to open, Tab inside the dialog, Escape with focus restored, a visible schedule validation error, explicit zero in review, and return to the filtered booking queue after approval. The resulting allocations and booking reservations were checked in PostgreSQL.
- Django system and migration drift checks, Git whitespace checks, and the affected JavaScript syntax checks passed. The complete serial PostgreSQL regression passed all 1,467 tests in 751.161 seconds with process-local MD5 test hashing. A parallel attempt encountered a PostgreSQL out-of-memory error.

Screenshots and viewport measurements are under `C:/Users/abrah/.codex/visualizations/2026/12/16/01a27d28-a429-7730-9375-41f50b86bedf/screenshots/`. Owner visual acceptance and screen-reader verification remain pending.

## Local development

The PostgreSQL rehearsal and Chrome servers used process-local fixture settings. Normal development startup uses the repository's existing environment and PostgreSQL configuration. Activate the existing virtual environment and run `python manage.py check` and `python manage.py runserver` from the project root. The historical account activation disposition is unchanged. [README](../README.md) · [UAT-S1](UAT_S1_ACCOUNT_ACTIVATION_ACCEPTANCE.md)
