# Allocation and assignment operations

Reservations originate in approved student bookings, administrative allocations or approved physical transfers. Staff open **Accommodation → Assignments** or follow the assignment link on the originating record. Students open **My accommodation**. **Current** shows active assignments and **History** includes concluded stays and reservations. Staff can use the directory’s **Lifecycle work** filter to find arrivals, overdue reservations and open transfers. Managers and administrators also see filters for extensions, checkout and eligibility reviews.

## Administrative allocation

Open the building's allocation workspace, select eligible students and review the arrival schedule and compatible inventory. An eligible student must have effective building authorization and no conflicting housing commitment.

| Method | Decision |
| --- | --- |
| Automatic | An authorized building operator executes system-selected allocation. The service validates eligibility and selects beds under transaction locks. |
| Recommended | The workspace ranks compatible rooms and suggests a mapping. The reviewed proposal remains subject to availability and authority at finalization. |
| Manual | An operator selects the exact student-to-bed mapping. Authorized finalization preserves that mapping or returns a conflict. |

Building staff may prepare human-selected proposals. Building managers and global administrators may finalize authorized selections within their scope. A group request can explicitly allow partial allocation. Review unresolved members before closing the request. A rejected stale proposal must be revised against current inventory. All methods create reservations, with check-in handled separately. See [architecture](SYSTEM_ARCHITECTURE.md#booking-and-allocation).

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

The destination requires compatible effective campus and building authorization. A global administrator may review a coordinated inter-building or inter-campus transfer with an explicit institutional placement change. Approval reserves the destination while retaining the source assignment and existing placement. On physical completion, the service revalidates the reviewed plan, closes the old building interval, creates the new authorization and changes the campus interval if required. An academic-year reference is optional for a coordinated campus change. Existing academic enrollment is preserved. A placement change outside the transfer workflow may require reconciliation of open housing commitments.

Managers or administrators can review and directly authorize an exact transfer within their permitted scope. Bulk transfer reviews map each occupied source to a distinct destination, with the batch decision validating the reviewed selection. Roommate-group transfers also require recorded participant consent. Group and bulk decision services lock all affected resources in tier and primary-key order before changing any member. Each resulting transfer retains its source/destination history and has a separate physical completion step.

See [transfer service](../apps/assignments/services/transfer_service.py), [coordinated placement](../apps/assignments/services/transfer_placement.py), [batch decisions](../apps/assignments/services/transfer_batch_service.py) and [roommate transfers](../apps/assignments/services/group_transfer_service.py).

## Deadline processing

Run from the project’s Python environment against the intended PostgreSQL database.

```shell
python manage.py process_assignment_deadlines
```

Ordinary reservations and approved transfer destinations use the campus-local calendar. The last grace day is inclusive. The command marks reservations overdue during grace, expires them after grace and can be rerun safely. Expiry releases the reserved destination of an approved transfer and preserves the source stay. The expected checkout date does not trigger departure. Configure recurring execution in the deployment job runner. For a demo, run the command manually.

Migration `assignments.0003_allow_transfer_cancellation_request_reason` permits a reason on a pending, approved or expired transfer when student cancellation request metadata exists. Existing completion and cancellation requirements and bed uniqueness constraints are preserved.
