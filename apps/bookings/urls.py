"""
URL configuration for the booking application.

I organize booking routes into five functional areas:

    - Individual student bookings
    - Group bookings and invitations
    - Roommate group management
    - Building booking periods
    - Staff booking review and allocation

Explicit resource paths are registered before dynamic identifier
paths to prevent Django from resolving a request to the wrong view.

The views, policies, and services remain responsible for authorization,
validation, and business operations.
"""

from django.urls import path

# Student booking views
from apps.bookings.views import (
    StudentBookingCreateView,
    StudentBookingDetailView,
    StudentBookingListView,
    StudentBookingWithdrawView,
    StudentGroupBookingCreateView,
    StudentBookingInvitationView,
)

# Roommate group views
from apps.bookings.views import (
    StudentRoommateGroupListView,
    StudentRoommateGroupFormView,
)

# Staff booking management views
from apps.bookings.views import (
    StaffBookingApproveView,
    StaffBookingDetailView,
    StaffBookingEntryView,
    StaffBookingQueueView,
    StaffBookingRejectView,
    StaffBookingLegacyCancelView,
    StaffBookingConfirmView,
    StaffBookingPrepareView,
    StaffGroupBookingConfirmView,
)

# Booking period views
from apps.bookings.views import (
    StaffBookingPeriodListView,
    StaffBookingPeriodCreateView,
    StaffBookingPeriodUpdateView,
)


app_name = "bookings"


urlpatterns = [
    # =========================================================
    # STUDENT BOOKINGS
    # =========================================================

    path(
        "",
        StudentBookingListView.as_view(),
        name="student_booking_list",
    ),
    path(
        "new/",
        StudentBookingCreateView.as_view(),
        name="student_booking_create",
    ),

    # =========================================================
    # GROUP BOOKINGS
    # =========================================================

    path(
        "group/new/",
        StudentGroupBookingCreateView.as_view(),
        name="student_group_booking_create",
    ),

    # =========================================================
    # ROOMMATE GROUP MANAGEMENT
    # =========================================================

    # I register explicit roommate group paths before dynamic
    # booking identifiers to keep both resources independent.

    path(
        "roommate-groups/",
        StudentRoommateGroupListView.as_view(),
        name="student_roommate_group_list",
    ),
    path(
        "roommate-groups/new/",
        StudentRoommateGroupFormView.as_view(),
        name="student_roommate_group_create",
    ),
    path(
        "roommate-groups/<str:group_pk>/edit/",
        StudentRoommateGroupFormView.as_view(),
        name="student_roommate_group_update",
    ),

    # =========================================================
    # STAFF BOOKING QUEUE
    # =========================================================

    # Each booking queue belongs to a specific building.
    # The corresponding views and policies enforce building scope.

    path("staff/", StaffBookingEntryView.as_view(), name="staff_booking_entry"),
    path(
        "staff/buildings/<str:building_pk>/",
        StaffBookingQueueView.as_view(),
        name="staff_booking_queue",
    ),

    # =========================================================
    # BOOKING PERIOD MANAGEMENT
    # =========================================================

    # I register booking period routes before the dynamic
    # staff booking detail route.
    #
    # Otherwise, Django would interpret "periods" as a booking
    # identifier and dispatch the request to StaffBookingDetailView.

    path(
        "staff/buildings/<str:building_pk>/periods/",
        StaffBookingPeriodListView.as_view(),
        name="staff_booking_period_list",
    ),
    path(
        "staff/buildings/<str:building_pk>/periods/new/",
        StaffBookingPeriodCreateView.as_view(),
        name="staff_booking_period_create",
    ),
    path(
        "staff/buildings/<str:building_pk>/periods/<str:period_pk>/edit/",
        StaffBookingPeriodUpdateView.as_view(),
        name="staff_booking_period_update",
    ),

    # =========================================================
    # STAFF BOOKING REVIEW
    # =========================================================

    path(
        "staff/buildings/<str:building_pk>/<str:pk>/",
        StaffBookingDetailView.as_view(),
        name="staff_booking_detail",
    ),
    path(
        "staff/buildings/<str:building_pk>/<str:pk>/approve/",
        StaffBookingApproveView.as_view(),
        name="staff_booking_approve",
    ),
    path(
        "staff/buildings/<str:building_pk>/<str:pk>/reject/",
        StaffBookingRejectView.as_view(),
        name="staff_booking_reject",
    ),

    # =========================================================
    # BOOKING ALLOCATION
    # =========================================================

    # Preserve existing bookmarks for explicit legacy reconciliation.

    path(
        "staff/buildings/<str:building_pk>/<str:pk>/cancel-legacy/",
        StaffBookingLegacyCancelView.as_view(),
        name="staff_booking_cancel_legacy",
    ),

    path(
        "staff/buildings/<str:building_pk>/<str:pk>/prepare/",
        StaffBookingPrepareView.as_view(),
        name="staff_booking_prepare",
    ),
    path(
        "staff/buildings/<str:building_pk>/<str:pk>/confirm/",
        StaffBookingConfirmView.as_view(),
        name="staff_booking_confirm",
    ),
    path(
        "staff/buildings/<str:building_pk>/<str:pk>/confirm-group/",
        StaffGroupBookingConfirmView.as_view(),
        name="staff_booking_confirm_group",
    ),

    # =========================================================
    # STUDENT BOOKING DETAILS AND LIFECYCLE OPERATIONS
    # =========================================================

    # I place generic booking identifier routes last to prevent
    # them from shadowing explicitly named resources.

    path(
        "<str:pk>/",
        StudentBookingDetailView.as_view(),
        name="student_booking_detail",
    ),
    path(
        "<str:pk>/withdraw/",
        StudentBookingWithdrawView.as_view(),
        name="student_booking_withdraw",
    ),
    path(
        "<str:pk>/invitation/",
        StudentBookingInvitationView.as_view(),
        name="student_booking_invitation",
    ),
]