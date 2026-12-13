# UAT-09.3 reservation cancellation

## Automated evidence

All 28 tests in `apps.assignments.tests.HousingLifecycleTests` passed on disposable PostgreSQL. The added case drives the existing GET and POST as an unrelated student and as the authorized building manager. It verifies both unauthorized requests are blocked, the authorized cancellation preserves the assignment and its allocation history with cancellation audit fields, and only the target bed becomes available. A second reservation and its bed, the campus placement, building designation and account access fields are checked against their prior states.

## Browser evidence

Fresh Chrome used the existing authenticated workspace and reservation detail, followed the cancellation link, submitted a reason through the native form and displayed the cancelled assignment. The disposable database independently confirmed the released bed and unchanged campus and building placement. The browser fixture used a global administrator. The automated test provides manager and out-of-scope student evidence.

## Product-owner acceptance

Owner manual acceptance remains pending. Verification required no production changes, migrations or owner database connections.
