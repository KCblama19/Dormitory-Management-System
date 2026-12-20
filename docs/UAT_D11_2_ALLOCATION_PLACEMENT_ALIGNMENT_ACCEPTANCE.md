# UAT-D11.2 Administrative allocation and placement alignment

Work started on `feature/production-readiness` at D11.1 commit `5539407646c4949cc3c01887747ad07c19377830`. The change uses the existing placement and allocation records and requires no migration.

## Before D11.2

The roster listed students whose active account, admission, housing eligibility, nationality and gender met the destination rules. It required an effective campus placement and an exact building designation on the planned check-in date. Both intervals include the start and exclude the end. Reviewed campus history is excluded, and enrollment is independent. The roster also excluded active reservations and occupancy, unfinished allocation requests and accepted participation in open bookings. Search omitted every excluded student, and retained selections that became invalid showed a generic message. An operator who needed a placement correction had to leave the allocation workspace.

## Workflow and authority

- Search still offers only eligible students for selection. It also explains blockers for matching records the actor can see and for retained selections that have become ineligible. The diagnostic list shows up to 15 additional search matches. A narrower search or institutional ID locates a specific record.
- A global administrator can use the Students step to review an addition when the destination campus and building are missing, or the building designation alone is missing. The review displays the student, campus, building and expected arrival as the effective date. The administrator supplies the reason and confirms the POST. Successful confirmation returns to the same building, schedule and search, retains currently eligible selections and clears the previous room, bed and recommendation choices. Operators can then select the newly eligible student and continue with Automatic, Recommended or Manual.
- The existing campus-placement service creates both records in one transaction when needed. The existing building-placement service adds a designation to the effective campus interval when that interval already exists. The signed review binds the administrator, destination, schedule, student, operation and existing campus version. On confirmation, the application rechecks authority, placement and housing commitments under the student lock. Scheduled conflicts and intervening changes return to roster review. No existing institutional interval is shortened in this workspace.
- Managers and building staff can see diagnostics for students with an effective designation or active assignment in their building. When search finds no in-scope record, the workspace directs them to a global administrator without confirming whether an out-of-scope student exists. Direct institutional authorization submissions require global authority.
- Reservations and occupancy continue through the existing assignment lifecycle. Open allocations and accepted open bookings also block contextual authorization. A scheduled or approved transfer relies on the existing housing workflow and its active source or destination commitment. An effective authorization at another campus or building requires the existing institutional decision flow. Exact inventory selection, approval and atomic reservation remain governed by the allocation services.

## Verification

Verification uses PostgreSQL 18.6 with ordinary planner settings and fictional records in disposable databases. Python 3.10.11 ran Django 5.2.20 and psycopg 3.3.9 with three test workers and a test-only MD5 password hasher. The focused allocation, concurrency and building placement suite passed all 40 tests in 47.339 seconds. The full regression passed all 1,511 tests in 337.214 seconds, including the existing rollback tests. PostgreSQL stopped after test database teardown. Django system and migration drift checks, Node syntax checks for 16 project scripts and Git whitespace checks passed.

Authenticated Chrome 159.0.8154.107 verification covered the workspace with these fixture accounts:

| Role and viewport | Observed result |
| --- | --- |
| Global administrator, 1440 × 900, JavaScript disabled | Searched for a student with a missing designation, reviewed the campus, building and effective date, supplied a reason and submitted the native form. The newly eligible student appeared in the roster. The existing selection, arrival and deadline survived. The next step offered all three methods. |
| Building manager, 390 × 900 | The search explained when to ask a global administrator. The form offered no authorization action and fit without horizontal scrolling. The manager could select the authorized student and proceed to accommodation. |
| Building staff, 1440 × 900 | The scoped view offered the same referral and let the operator continue to accommodation once the student was eligible. |

Browser evidence includes `d112-admin-native-review.png`, `d112mgr-scope.png` and `d112staff-scope.png`. The browser replay covers roster and authorization behavior through method selection. Exact reservations and proposal approvals are exercised by PostgreSQL tests.
