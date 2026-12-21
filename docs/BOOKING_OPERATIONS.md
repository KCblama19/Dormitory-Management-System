# Booking operations

## Booking and approval

1. Sign in as a global administrator or the building manager. Open **Bookings**, select the building if prompted, then open **Booking periods**. Create a window whose opening and closing cover the intended booking time. Enter both values in the campus timezone. Opening is inclusive and closing is exclusive.
2. Sign in as an eligible student whose campus placement and compatible building authorization cover the planned check-in. Open **Bookings → Find a room**, enter the date, choose the period and select the exact compatible bed. The application holds that bed and enters **Pending admin review**. Search results are a point-in-time view of capacity.
3. For a group, create a roster under **Roommate groups** and open **Book with roommates**. Review the participant-to-bed mapping and submit. Each named roommate opens **Bookings → Invitations** and responds. A decline closes the application. The final acceptance places holds for the exact mapping in one transaction, after rechecking the current booking period, eligibility and inventory. If the selected bed mapping becomes invalid, the application is invalidated and the group must submit a new mapping. Expired consent closes the booking. Other validation conflicts leave the request subject to the applicable withdrawal or retry rules.
4. The manager or administrator opens **Booking reviews** and checks the exact mapping and check-in schedule. Authorized approval atomically consumes the holds and creates reserved assignments for those beds. The Automatic, Recommended and Manual methods belong to administrative allocation. Legacy booking records awaiting an allocation decision follow the reconciliation path.
5. Check the **History** view and the resulting reservation link. Students see their own reservation under **My accommodation**. Staff can follow the resulting reservation and its completed booking-origin allocation record. The approval creates this provenance record and exact assignments in the same transaction. Legacy unresolved allocation records follow their explicit reconciliation path. Withdrawal and rejection release any live holds for the allowed state. Continue from the reservation with [assignment operations](ASSIGNMENT_OPERATIONS.md).

## Deadlines

Run the following command from the project environment on PostgreSQL. Schedule it at a regular interval in the deployment job runner. For local demonstrations, run it manually.

```shell
python manage.py process_booking_deadlines
```

The command checks due records and rechecks the deadline and state under the booking locks before expiring a request. It releases persisted open holds and cancels any unresolved booking allocation. It preserves completed reservations and reports the number expired, skipped and failed. Re-running it is safe.

The group consent deadline is saved from the booking window at submission. The last acceptance rechecks the current window and starts a new hold deadline. Solo submissions start their hold deadline immediately. The default hold duration is 48 hours. Editing a booking period does not rewrite stored deadlines.

## Verification

Tests cover date and period boundaries, scope and forged selections, group consent, exact bed mappings, concurrent claims, closure, expiration and rollback. Historical browser observations include booking submission, group invitation acceptance by keyboard, invalid review schedules and reservation navigation at desktop and narrow widths. The [testing reference](TESTING.md) records the evidence boundary and the research study provides [contention and rollback measurements](research/CAMPUSDORM_PERFORMANCE_EVALUATION.md#contention-and-controlled-failures).
