# Booking operations

## Demonstration

1. Sign in as a global administrator or the building manager. Open **Bookings**, select the building if prompted, then open **Booking periods**. Create a window whose opening and closing surround the demonstration time. Enter both values in the campus timezone. Opening is inclusive and closing is exclusive.
2. Sign in as an eligible student with a campus placement that covers the planned check-in. Open **Bookings → Find a room**, enter the date, choose a compatible room and select a period. The application holds one bed and enters **Pending admin review**. Search results are a point-in-time view of capacity.
3. For a group, create a roster under **Roommate groups** and open **Book with roommates**. Review the roster and submit. Each named roommate opens **Bookings → Invitations** and responds. A decline closes the application. The final acceptance places all holds in the selected room in one transaction, after rechecking the current booking period, eligibility and inventory. If that check fails, the final invitee can retry or decline, and the organizer can withdraw.
4. The manager or administrator opens **Booking reviews** for the building and reviews the pending request. Enter a check-in deadline, optionally record expected checkout and decision notes, and set grace days as needed. **Automatic** creates reservations immediately. **Recommended** and **Manual** retain holds and use the strategy saved at approval. Building staff can prepare a solo proposal for the held bed. Group proposals already contain the full mapping of members to held beds. A manager or administrator reviews and confirms the exact proposal in Bookings.
5. Check the **History** view and the resulting reservation link. Students see their own reservation under **My accommodation**. Staff can navigate between the booking and its linked allocation. Withdrawal and rejection release any live holds for the allowed state. Continue from the reservation with [assignment operations](ASSIGNMENT_OPERATIONS.md).

## Deadlines

Run the following command from the project environment on PostgreSQL. Schedule it at a regular interval in the deployment job runner. For a demo it can be run manually.

```shell
python manage.py process_booking_deadlines
```

The command checks due records and rechecks the deadline and state under the booking locks before expiring a request. It releases persisted open holds and cancels any unresolved booking allocation. It preserves completed reservations and reports the number expired, skipped and failed. Re-running it is safe.

The group consent deadline is saved from the booking window at submission. The last acceptance rechecks the current window and starts a new hold deadline. Solo submissions start their hold deadline immediately. The default hold duration is 48 hours. Editing a booking period does not rewrite stored deadlines.

## Phase 10 coverage

| Area | Verification |
| --- | --- |
| Discovery and student booking | Django requests and PostgreSQL assertions for date coverage, open windows, availability, forged IDs, role/scope, CSRF, roster snapshot and own reservation links |
| Review and allocation | Automatic, Recommended and Manual solo/group workflows, retained group holds, competing claims, wrong or stale proposals, role and building scope, and exactly-once reservation creation |
| Closure and deadlines | Consent, decline, withdrawal, rejection, expiration, terminal history, period timezone parsing and repeat command execution |
| Concurrent claims | Independent PostgreSQL sessions cover last acceptance versus solo/administrative allocation and last acceptance versus withdrawal/expiry |

Chrome smoke checks used a temporary PostgreSQL test database and fictional accounts. At 1440 px, Chrome created a window, submitted a solo booking, prepared and confirmed the proposal, and followed the reservation link. At 390 px, Chrome submitted a group booking, accepted the invitation by keyboard, exercised an invalid review schedule, and confirmed the group proposal.

Defined booking states and deadline settings are unchanged. Phase 10 requires no migration or dependency.
