# Dormitory Management System functional walkthrough

## Prepare a fictional PostgreSQL environment

1. Point the project environment at a separate demo database and run `python manage.py migrate`. Use the project virtual environment. Prepare a global administrator, a building manager, a building staff member and separate eligible students for the solo application and the roommate group. Use fictional institutional IDs, dates of birth and contact details. Keep any claim credentials private.
2. As administrator, create an active university and campus with its IANA timezone, an active bed configuration and a building. Use the building's **Setup** action to generate floors, rooms and beds. Keep at least one twin room for the group and a different room for the solo path. Assign both workers to the demo building. See [Campus and building setup](ACCOMMODATION_SETUP.md).
3. Create the academic catalog and current academic year. Give each student a current primary enrollment, accepted admission, eligible status and a campus placement covering the planned arrival. Match the room's population and gender rules. Provision profiles individually or use **Bulk imports** to upload, map, preview and confirm a fictional roster, then run the worker and retrieve the owner-scoped results. See [Bulk profile imports](BULK_PROFILE_IMPORT.md).

## Walk through the four workspaces

| Role | Demo path |
| --- | --- |
| Global administrator | Open **Overview** and show the institution totals, inventory and system-wide work queues. Follow Booking management to the building picker and return. |
| Student | Use **Activate account** with the supplied claim credentials, complete the claim and sign in. Show profile readiness and the empty **Current accommodation** panel. Find a room, choose an active period and submit a solo application. Show the application on Overview. |
| Student group | Have a different student save a roommate group using the fictional student IDs, then submit a group booking. Each invited student opens the invitation from Overview and accepts. Show the pending consent state before final acceptance and the review state after the holds are placed. |
| Building manager | Create or confirm that a booking period is open in the campus timezone before submitting either booking. From Overview, open the pending review queue and approve a booking. With Automatic allocation, approval creates the reservation. With Manual or Recommended, follow the saved booking strategy and confirm the prepared proposal in Bookings. Return to Overview and compare holds and reservations. |
| Building staff | Open the arrival reservations queue from Overview and follow the reservation to check in the student when eligible. Return to Overview and confirm that the reserved bed is now occupied. |
| Student and manager | From the student's assignment detail, request a same-building transfer or checkout. As manager, open the corresponding queue, review the request and complete the existing workflow. For a transfer, compare the occupied source and reserved destination before completing the move. |

See [Booking operations](BOOKING_OPERATIONS.md) and [Assignment operations](ASSIGNMENT_OPERATIONS.md) for strategy-specific, deadline and lifecycle details.

## Run deadline processing manually

Run these against the fictional demo database when demonstrating past-deadline records:

```shell
python manage.py process_booking_deadlines
python manage.py process_assignment_deadlines
```

Refresh Overview after processing to see the persisted outcomes. Scheduling and deployment, and acceptance with personal bulk-import data, remain deferred.
