# UAT-D9.4 roommate group transfers

Baseline `b9995425ea632611332c9432a1937978034d9d60` on `feature/production-readiness`.

## Consent and authorization

- Administrative group moves use the same transfer batch and individual transfer records as bulk relocation. The exact destination beds must all be in one compatible room. Building staff can propose a group move, managers can authorize it in their building, and only global administrators can authorize a move across buildings or campuses.
- A student organizer selects from their existing roommate group's eligible checked-in occupants in the same building, including their own stay. The shared batch stores the schedule and reason. Each scoped invitation stores an exact source and destination pair and each acceptance records a digest of the entire reviewed plan. Students can respond only for themselves.
- Inviting roommates creates no individual transfer or reservation. Unanimous consent revalidates the full group and opens the existing transfer review. A decline or a withdrawal before approval closes the original request. Material changes require a new reviewed plan and consent. Authorization reserves the exact room mapping atomically, and individual completion, cancellation and expiration retain the existing physical lifecycle.

## Verification

- The focused PostgreSQL assignment and booking suite passed 123 tests. Coverage includes concurrent consent, consent racing an individual transfer, roster and material changes, stale and forged review state, single-room capacity, approval rollback, independent completion and cancellation, and existing roommate booking workflows. The migration replay preserved D9.3 bulk records and exact destinations.
- Authenticated Chrome compared the D9.3 entry points and captured the new student and staff group workflows at 1440, 1280, 1024, 768, 390 and 320 CSS pixels. It checked document width, visible keyboard focus and server-rendered progress. The no-application-JavaScript replay rejected a split-room mapping, issued the reviewed invitations, recorded each student's own acceptance, and showed the request to the manager only after unanimity. The manager authorized the group and completed one physical move. The student view then showed one of two transferred.
- PostgreSQL verified consent bound to the exact two-bed mapping, a single destination room, the completed move with simultaneous source checkout and destination check-in, the other source still occupied and its destination still reserved, and unchanged institutional placement and inherited grace.
- Django system checks, migration drift checks, JavaScript syntax checks and Git whitespace checks passed. The full serial PostgreSQL regression passed all 1,491 tests in 317.402 seconds. Earlier attempts were interrupted by slow existing allocation roster queries. The passing run used process-local test hashing, JIT disabled, nested-loop joins discouraged, and a two-minute statement timeout. The application and its PostgreSQL configuration retain their existing settings.

Screenshots and viewport measurements are under `C:/Users/abrah/.codex/visualizations/2026/12/16/01a27d28-a429-7730-9375-41f50b86bedf/d9-4/screenshots/`. Owner visual acceptance and screen-reader testing remain pending.
