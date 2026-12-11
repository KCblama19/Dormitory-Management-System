# Assignment operations

Use fictional, eligible students in an isolated PostgreSQL database for a demo. Create reservations through Bookings or Allocations. Staff open **Accommodation → Assignments** or follow the assignment link on the originating record. Students open **My accommodation**. **Current** shows active assignments and **History** includes concluded stays and reservations. Staff can use the directory’s **Lifecycle work** filter to find arrivals, overdue reservations and open transfers. Managers and administrators also see filters for extensions, checkout and eligibility reviews.

## Reservation and arrival

1. As the assigned building worker or a global administrator, open an ordinary reservation and choose **Check in**. Before the expected arrival date, choose explicit early approval. Keep the existing bed and reservation through check-in.
2. As the student owner, choose **Request deadline extension** and enter a later deadline. The current deadline and grace continue until the building manager or a global administrator approves. Rejection preserves the existing dates. A request can still be rejected after the reservation closes.
3. The student owner, assigned worker or global administrator can **Cancel reservation** while an ordinary reservation remains reserved. Enter a reason. The bed becomes available for future commitments according to its physical condition. The cancelled record stays in history, and operational cancellation reasons remain staff-scoped.
4. A qualifying student profile change flags the active assignment for **Eligibility review**. The manager or global administrator records a decision. Pending or rejected review prevents arrival or applicable transfer completion. An eligibility decision preserves existing occupancy.

## Checkout and termination

The student chooses **Request checkout** and enters a desired date. A manager or global administrator can reject the request or approve after confirming physical departure. Approval closes the stay and records the actual departure. The manager or global administrator can independently **Terminate assignment** for a checked-in stay after entering the reason and confirming physical departure. Resolve pending and approved transfers before releasing the source bed by either route. This keeps destination claims and their decision history consistent.

## Transfers

1. From a checked-in assignment, choose **Request transfer**, select a compatible bed and enter a reason. Students also supply a proposed move date. Students and building workers can initiate within the current building. Only global administrators can move a student between buildings or campuses.
2. A building manager or global administrator chooses **Review transfer**. Approval creates a reservation for the exact destination bed and retains the occupied source bed. A pending transfer records a proposed destination without reserving it.
3. Choose **Complete transfer** once the student has moved. Confirm the physical move and explicitly approve an early move when applicable. Completion checks in the destination and closes the source atomically. Authorized viewers can follow both assignment records. Student owners see their own cross-building and cross-campus outcomes.
4. A student can request cancellation of their same-building move. Authorized building workers or a global administrator can process the request or cancel an open transfer with a reason. Cancellation preserves the student’s reason when supplied, releases any destination reservation and leaves the source occupied. A pending cancellation blocks transfer approval and completion.

The student needs an active current-year academic placement at the destination campus. Where a campus change is required, the authorized administrator changes the academic placement through Profiles first. A housing transfer preserves the academic records. The services recheck placement, eligibility, inventory, assignments and booking holds under PostgreSQL locks.

## Deadline processing

Run from the project’s Python environment against the intended PostgreSQL database.

```shell
python manage.py process_assignment_deadlines
```

Ordinary reservations and approved transfer destinations use the campus-local calendar. The last grace day is inclusive. The command marks reservations overdue during grace, expires them after grace and can be rerun safely. Expiry releases the reserved destination of an approved transfer and preserves the source stay. The expected checkout date does not trigger departure. Configure recurring execution in the deployment job runner. For a demo, run the command manually.

Migration `assignments.0003_allow_transfer_cancellation_request_reason` permits a reason on a pending, approved or expired transfer when student cancellation request metadata exists. Existing completion and cancellation requirements and bed uniqueness constraints are preserved.
