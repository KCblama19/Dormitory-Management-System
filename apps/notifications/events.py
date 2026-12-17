from collections import namedtuple

from django.utils.translation import gettext_lazy as _


Content = namedtuple("Content", ("category", "title", "description", "destination"))
ACCOUNT = _("Account")
BOOKING = _("Booking")
ALLOCATION = _("Allocation")
HOUSING = _("Accommodation")
TRANSFER = _("Transfer")
IMPORT = _("Import")

EVENTS = {
    "activated": Content(ACCOUNT, _("Account activated"), _("Your CampusDorm account is ready to use."), ""),
    "housing_authorized": Content(HOUSING, _("Building authorization recorded"), _("Check your profile for the building and effective date."), "profile"),
    "booking_submitted": Content(BOOKING, _("Booking submitted"), _("Open your booking to follow its progress."), "booking"),
    "booking_invited": Content(BOOKING, _("Group booking invitation"), _("Review your selected bed and respond to the group booking."), "booking"),
    "booking_accepted": Content(BOOKING, _("Roommate accepted"), _("A participant accepted their place in your booking."), "booking"),
    "booking_declined": Content(BOOKING, _("Roommate declined"), _("A participant declined their place in your booking."), "booking"),
    "booking_review": Content(BOOKING, _("Booking ready for review"), _("The selected beds are held while this request awaits a decision."), "booking_review"),
    "booking_approved": Content(BOOKING, _("Booking approved"), _("Your bed is reserved. Review the booking for your arrival details."), "booking"),
    "booking_rejected": Content(BOOKING, _("Booking rejected"), _("Open the booking to see its recorded decision."), "booking"),
    "booking_cancelled": Content(BOOKING, _("Booking cancelled"), _("The booking has closed and any holds have been released."), "booking"),
    "booking_invalidated": Content(BOOKING, _("Booking could not proceed"), _("The selected booking can no longer proceed. Open it for the recorded outcome."), "booking"),
    "booking_expired": Content(BOOKING, _("Booking expired"), _("The booking closed when its response or review window ended."), "booking"),
    "allocation_review": Content(ALLOCATION, _("Allocation proposal ready"), _("Review the proposed bed selection before making a decision."), "allocation"),
    "reserved": Content(HOUSING, _("Accommodation reserved"), _("Open your reservation for arrival and check-in details."), "assignment"),
    "reservation_cancelled": Content(HOUSING, _("Reservation cancelled"), _("Open the reservation to see the recorded cancellation."), "assignment"),
    "checked_in": Content(HOUSING, _("Check-in recorded"), _("Your accommodation record shows that you have checked in."), "assignment"),
    "arrival_due": Content(HOUSING, _("Check-in deadline approaching"), _("Open the reservation to confirm the arrival deadline."), "assignment"),
    "arrival_overdue": Content(HOUSING, _("Check-in overdue"), _("Open the reservation to check the remaining arrival window."), "assignment"),
    "reservation_expired": Content(HOUSING, _("Reservation expired"), _("The arrival window ended and the reservation has closed."), "assignment"),
    "departure_due": Content(HOUSING, _("Scheduled departure approaching"), _("Check the accommodation record for its current departure date."), "assignment"),
    "departure_overdue": Content(HOUSING, _("Scheduled departure has passed"), _("Review the accommodation record and confirm the student’s current status."), "assignment"),
    "assignment_ended": Content(HOUSING, _("Accommodation ended"), _("Check your accommodation record for the recorded outcome."), "assignment"),
    "extension_approved": Content(HOUSING, _("Extension approved"), _("Review your reservation for the updated deadline."), "assignment"),
    "extension_rejected": Content(HOUSING, _("Extension declined"), _("Review your reservation for the current deadline."), "assignment"),
    "checkout_approved": Content(HOUSING, _("Checkout recorded"), _("Your accommodation record shows that checkout was completed."), "assignment"),
    "checkout_rejected": Content(HOUSING, _("Checkout request declined"), _("Review your accommodation record for the decision."), "assignment"),
    "extension_review": Content(HOUSING, _("Deadline extension requested"), _("Review the extension request on the reservation."), "assignment"),
    "checkout_review": Content(HOUSING, _("Checkout requested"), _("Review the request and verify physical departure before approval."), "assignment"),
    "group_transfer_invited": Content(TRANSFER, _("Group transfer invitation"), _("Review the proposed move and record your consent decision."), "group_transfer"),
    "group_transfer_response": Content(TRANSFER, _("Group transfer response recorded"), _("Open the group transfer for the latest consent status."), "group_transfer"),
    "transfer_batch_review": Content(TRANSFER, _("Transfer batch ready for review"), _("Review the proposed moves together before recording a decision."), "transfer_batch"),
    "transfer_review": Content(TRANSFER, _("Transfer ready for review"), _("Open the accommodation record to review the transfer request."), "assignment"),
    "transfer_requested": Content(TRANSFER, _("Transfer requested"), _("A transfer request has been recorded for your accommodation."), "assignment"),
    "transfer_approved": Content(TRANSFER, _("Transfer approved"), _("Review the approved move details in your accommodation record."), "assignment"),
    "transfer_rejected": Content(TRANSFER, _("Transfer declined"), _("Review the recorded decision in your accommodation record."), "assignment"),
    "transfer_cancelled": Content(TRANSFER, _("Transfer cancelled"), _("Review your current accommodation record."), "assignment"),
    "transfer_completed": Content(TRANSFER, _("Transfer completed"), _("Your accommodation record shows that the move is complete."), "assignment"),
    "transfer_cancellation_review": Content(TRANSFER, _("Transfer cancellation requested"), _("Review the cancellation request before proceeding with the move."), "assignment"),
    "import_completed": Content(IMPORT, _("Student import completed"), _("Open the batch to review the results."), "import"),
    "import_errors": Content(IMPORT, _("Student import completed with errors"), _("Open the batch to review rows that need attention."), "import"),
    "import_interrupted": Content(IMPORT, _("Student import interrupted"), _("Open the batch to check its progress and follow the import recovery procedure."), "import"),
}
