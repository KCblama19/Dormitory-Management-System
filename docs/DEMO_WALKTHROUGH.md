# Dormitory Management System functional walkthrough

Use the [seeded presentation guide](DEMONSTRATION_GUIDE.md) for repeatable release demonstrations. This walkthrough also supports manual preparation.

## Prepare a fictional PostgreSQL environment

1. Point the project environment at a separate demo database and run `python manage.py migrate`. Use the project virtual environment. Prepare a global administrator, a building manager, a building staff member and separate eligible students for the solo application and the roommate group. Use fictional institutional IDs, dates of birth and contact details. Keep any claim credentials private.
2. As administrator, create an active university and campus with its IANA timezone, an active bed configuration and a building. Use the building's **Setup** action to generate floors, rooms and beds. Keep at least one twin room for the group and a different room for the solo path. Assign both workers to the demo building. See [Campus and building setup](ACCOMMODATION_SETUP.md).
3. Give each student accepted admission, a campus placement and a compatible building authorization covering the planned arrival. Match the room's population and gender rules. Use the academic catalog if demonstrating enrollment. Provision profiles individually or use **Bulk imports** to upload, map, preview and confirm a fictional roster, then run the worker and retrieve the owner-scoped results. See [Bulk profile imports](BULK_PROFILE_IMPORT.md).

## Walk through the four workspaces

| Role | Demo path |
| --- | --- |
| Global administrator | Open **Overview** and show the institution totals, inventory and system-wide work queues. Follow Booking management to the building picker and return. |
| Student | Use **Activate account** with the supplied claim credentials, complete the claim and sign in. Show profile readiness and the empty **Current accommodation** panel. Find a room, choose an active period and submit a solo application. Show the application on Overview. |
| Student group | Have a different student save a roommate group using the fictional student IDs, then submit a group booking. Each invited student opens the invitation from Overview and accepts. Show the pending consent state before final acceptance and the review state after the holds are placed. |
| Building manager | Confirm that a booking period is open in the campus timezone. From Overview, approve the exact mapping in the review queue and compare the consumed holds and resulting reservations. Demonstrate Automatic, Recommended and Manual from the administrative allocation workspace. |
| Building staff | Open the arrival reservations queue from Overview and follow the reservation to check in the student when eligible. Return to Overview and confirm that the reserved bed is now occupied. |
| Student and manager | From the student's assignment detail, request a same-building transfer or checkout. As manager, open the corresponding queue, review the request and complete the existing workflow. For a transfer, compare the occupied source and reserved destination before completing the move. |

See [Booking operations](BOOKING_OPERATIONS.md) and [Assignment operations](ASSIGNMENT_OPERATIONS.md) for deadline and lifecycle details.

## Run deadline processing manually

Run these against the fictional demo database when demonstrating past-deadline records:

```shell
python manage.py process_booking_deadlines
python manage.py process_assignment_deadlines
```

Refresh Overview after processing to see the persisted outcomes. Scheduling and deployment, and acceptance with personal bulk-import data, remain deferred.
