# CampusDorm demonstration guide

## Provision the general demo

Use a dedicated, empty PostgreSQL development database and configure the loopback connection (`127.0.0.1`) as described in the [installation guide](../README.md#getting-started). Apply migrations and confirm the database identity. Choose a fictional password and provision the fixture:

```powershell
$env:DMS_DEMO_PASSWORD = '<chosen fictional password>'
python manage.py provision_demo --database-name campusdorm_demo
Remove-Item Env:DMS_DEMO_PASSWORD
```

On Linux/macOS, export and unset the same environment variable in the shell. Replace `campusdorm_demo` with the actual configured name. The command refuses production settings and checks the connected host, port and database. The D11DEMO university marker makes repeat invocation a no-op. Existing fixture dates remain unchanged.

The general demo contains two campuses, two halls, four floors, sixteen rooms, twenty-eight beds, a global administrator, three building operators, six students, campus/building authorizations, reservations, occupancy, a booking hold, allocation proposal, checkout and transfer requests, notices and audit records.

| Role | Fictional sign-in identifier |
| --- | --- |
| Global administrator | demo.admin@example.test |
| Birch Hall manager | DEMO-MGR |
| Birch Hall staff | DEMO-STAFF |
| Cedar Hall manager | DEMO-HILL |
| Student | DEMO001 through DEMO006 |

Start the web server and use the password selected at provisioning. Use separate browser sessions to compare scope. Reception dates reflect the provisioning day in each campus timezone. Create a new isolated demo database for a clean replay.

For manual fixture preparation, create an active university, campus and compatible building configuration, generate inventory, assign operators to the building, and provision students with accepted admission, housing eligibility and effective building authorization. Enrollment can be demonstrated separately. Use the account claim path with fictional temporary credentials, institutional ID and date of birth. For deadline demonstrations run the booking and assignment deadline commands against the fictional database and observe the persisted outcomes.

## Prepare the research recovery fixture

The P13.5 recovery fixture serves the fault-recovery and research presentation scenarios below. Its institutions, identifiers and data differ from the general demo.

Use the checked-in recovery fixture. It seeds a fictional institution, one configured campus and building, three twin rooms, scoped staff, eligible students, a consented booking with two holds, an approved solo reservation, occupancy and a pending physical transfer. The eight-student fixture includes a confirmed import with one of two rows committed. For a live allocation or booking write, confirm that there is an eligible uncommitted student and compatible free bed. Add a small room through the inventory workspace if needed. A second campus can be added live or before the presentation to illustrate institutional scope.

1. Start a dedicated, password-protected PostgreSQL cluster bound to loopback on a nondefault port. Record its port, role, data directory and system identifier. Create a fresh database from template0 with a unique name such as `p135_demo_defense01`. Query `SELECT current_database(), current_user, inet_server_port(), current_setting('data_directory');` with the same connection parameters and verify the system identifier against the cluster record before changing data.
2. Follow the environment and migration steps in the [fixture guide](../benchmarks/p13_5/README.md). Set the connection fields explicitly, generate the Django and import keys, use a single `.example.test` allowed host for fixture preparation, and run `python -m benchmarks.p13_5.evaluate seed --size 8` after migration. Confirm fixture state with `python -m benchmarks.p13_5.evaluate verify` before allowing the worker to consume the staged batch. Keep the keys in the presenter environment.
3. For loopback HTTP set `DJANGO_ENVIRONMENT=development`, `DJANGO_DEBUG=false` and `DJANGO_ALLOWED_HOSTS=127.0.0.1`. Keep the same database connection and keys. Run `python manage.py runserver 127.0.0.1:8000 --insecure --noreload`. Visit `/health/live/` and `/health/ready/`, then sign into separate browser profiles as administrator `lifecycle@example.test`, manager `LIFEMGR`, staff `LIFEWORK` and student `DR0000`. Retrieve the public **fixture-only** password from the fixture's verification function. Keep claim receipts and password entry off the shared screen.
4. If showing worker recovery or claim, leave the staged batch intact until that segment. Start `python manage.py process_profile_imports --continuous` in a second terminal with the same environment, then use the administrator's import detail to see the final two row outcomes. For an automated preflight on a separate seed, use `python -m benchmarks.p13_5.evaluate worker-proof` with the original production fixture settings.
5. Stop the web process and the worker with Ctrl+C, allowing the worker to finish its atomic row, then stop only the named demo PostgreSQL instance with `pg_ctl -D <demo-data-directory> stop -m fast`. For a replay, create a fresh uniquely named database and seed again. This avoids destructive reset entirely. Keep the previous fixture isolated until its retention decision is made. For a private remote presentation, screen-share the loopback app.

The fixture uses dates relative to seed time. Seed on presentation day, check the booking window and arrival deadlines in the campus timezone, and verify the routes in each signed-in profile before sharing the screen. See the [deployment guide](DEPLOYMENT_GUIDE.md#on-demand-demonstration) for setup details.

## Five-minute supervisor demonstration

| Time and role | Start and navigation | Expected outcome and evidence |
| --- | --- | --- |
| 0:00–1:15 · Administrator | Open Overview, then campus → building → floor inventory. Have a second fictional campus available if you want to compare scope. | Explain why the institution governs eligibility while building staff operate inventory. Capture the hierarchy and the linked floor map. |
| 1:15–2:30 · Manager | Open Assignments → allocation workspace for the building. Select an eligible student and preview Recommended. | Compare an eligible suggestion to the exact student-to-bed review. Use a review screenshot if the rehearsal already consumed the spare bed. |
| 2:30–4:10 · Student and manager | Open Bookings and show the group's detail and the manager's review queue. Compare with the approved solo reservation. | Explain invitations, unanimous consent, holds and the single atomic approval that creates exact reservations. Capture the chosen bed on both the booking and assignment. |
| 4:10–5:00 · Presenter | Open the roster performance figure and the research index. | Describe the measured 900-student SQL median of 141.56 → 15.10 ms, the four-client median tradeoff and the contention outcomes. Tie the evidence to testable questions about transactions and query plans. |

If interrupted, switch to the prepared group and approved-solo pages. Keep the relevant pages and research figures available for an interrupted presentation.

## Ten- to fifteen-minute thesis defense

| Time and role | Start and navigation | Expected outcome and evidence |
| --- | --- | --- |
| 0:00–3:00 · Administrator | Use Overview → campus/building/floor; open People → Students and the seeded bulk import. Optionally create a small fictional profile. | Show parent context, the placement and building authorization on a student, and how provisioning supplies an account claim. Capture the student profile and filtered inventory. |
| 3:00–6:00 · Staff and manager | Use a free student/bed and the allocation workspace. Show Automatic selection, Recommended ranking and Manual mapping. Let staff queue a human-selected proposal, then have the manager confirm its reviewed bed. | Show the reservation and scope-specific action affordances. Explain why the booking approval path and administrative proposal path differ. |
| 6:00–9:00 · Student and manager | Use Bookings → Find a room or the seeded group and solo states. For a live group, prepare separate roommate sessions and enough free compatible beds. Show the second roommate's invitation and the manager's decision. | Capture the pending consent or hold state and the final exact-bed reservation. Check the window in campus time. |
| 9:00–12:00 · Staff and manager | Open the arrival queue, check in a reserved student and open the seed's approved transfer. Confirm physical movement only when ready. | Show reserved → occupied and the transfer's source history and destination. Use the seeded cancelled reservation to show retained history. |
| 12:00–15:00 · Administrator and presenter | Start the worker on the staged import, refresh its detail, then show readiness and the recovery and performance results. | Show two completed import rows and connect that demonstration to the measured restart and restore results. |

If interrupted after a write, reopen the affected queue and inspect the saved outcome before submitting anything again. Resume the worker against the same database for a partially processed import. Use a newly seeded database for a complete replay.

## Extended technical walkthrough

| Subject and role | Starting state and navigation | Outcome and evidence | Resume point |
| --- | --- | --- | --- |
| Scope and authority · administrator, manager and staff | Compare the same scoped directory or proposal across the separate profiles. Use two fictional buildings for the boundary example. | Show filtered counts and policy-approved actions. Explain actor reload, transaction locks and current scope. | Return to each role's Overview. |
| Group and bulk movement · manager and students | Prepare occupied sources and compatible vacant destinations, then use the applicable transfer workspace and review. | Show exact mapping and consent where applicable, retained source occupancy before completion, then historical source and occupied destination. Capture both sides of the move. | Inspect transfer detail before attempting completion again. |
| Deadlines and recovery · operator | Prepare a fictional expired case, run `python manage.py run_operational_maintenance housing`, then replay. Walk through the restore evidence or rehearse into a new empty restore destination. | Show campus-local expiration, repeat safety, readiness and row/fingerprint comparison. | Reopen the same case, or reconnect the demo web process to the verified demo database. |
| Reproducibility · reviewer | Open SQL plans, raw results and figures from the evidence index. | Explain sample sizes, query work, rollback checks and limitations of single-host measurements. | Keep an offline copy of the figures and results available. |

[Campus setup](ACCOMMODATION_SETUP.md) · [Booking operations](BOOKING_OPERATIONS.md) · [Assignment operations](ASSIGNMENT_OPERATIONS.md) · [Research evidence](research/CAMPUSDORM_RESEARCH_EVIDENCE_INDEX.md)
