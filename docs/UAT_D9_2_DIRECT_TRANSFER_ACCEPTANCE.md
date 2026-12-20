# UAT-D9.2 direct individual transfer authorization

Baseline `c42dbd899a7f2b92f7b31330dd228977d7d26400` on `feature/production-readiness`.

The individual transfer route now offers managers and global administrators an exact-bed review and direct authorization. The review covers the student, source and destination beds, campus-local move date, reason and any coordinated institutional placement. The signed review binds those details to the actor and source assignment. Students and building staff continue through the existing request and proposal paths.

The service takes the existing transfer resource locks once and uses the same locked request and approval operations as the two-stage workflow. It writes the transfer, both actor references and the exact reservation in one transaction. The original bed remains occupied and the institutional placement remains effective until physical completion. Destination grace continues to come from the source assignment. This checkpoint adds no migration.

## Verification

- The focused PostgreSQL assignment suite passed 63 tests in 168.212 seconds. Tests cover direct authorization scope, review integrity, existing transfer workflows, exact-bed contention, rollback after reservation failure, and separate physical completion and placement changes.
- Authenticated Chrome compared the D9.1 templates and the direct transfer screens at 1440, 1280, 1024, 768, 390 and 320 CSS pixels. The after run checked document width and server-rendered progress. It opened the student request, building staff proposal and manager authorization paths with their corresponding roles.
- With application scripts blocked, a manager reviewed the exact destination, returned to editing with the reason intact, authorized the transfer and returned to the filtered assignment queue. PostgreSQL confirmed the destination reservation, actor records and inherited grace while the source remained occupied and the student's placement stayed in effect.
- With scripting enabled, the transfer completion drawer accepted Enter to open and Tab inside the dialog. It showed the server validation error with focus in the drawer and restored focus on Escape. The canonical completion form then recorded the physical move. PostgreSQL confirmed that it occupied the exact destination and released the source at the same timestamp.
- Django's system and migration drift checks and Git whitespace checks passed. All 1,471 tests passed in the complete serial PostgreSQL regression in 825.603 seconds using process-local MD5 test hashing.

Screenshots and viewport measurements are under `C:/Users/abrah/.codex/visualizations/2026/12/16/01a27d28-a429-7730-9375-41f50b86bedf/d9-2/screenshots/`. Owner visual acceptance and screen-reader testing remain pending.
