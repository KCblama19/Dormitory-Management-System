from django.urls import path

from apps.bookings.views import (
    StudentBookingCreateView,
    StudentBookingDetailView,
    StudentBookingListView,
    StudentBookingWithdrawView,
    StaffBookingApproveView,
    StaffBookingDecisionView,
    StaffBookingDetailView,
    StaffBookingQueueView,
    StaffBookingRejectView,
    StaffBookingConfirmView,
    StaffBookingPrepareView,
    StaffBookingPeriodListView,
    StaffBookingPeriodCreateView,
    StaffBookingPeriodUpdateView,
    StaffGroupBookingConfirmView,
    StudentGroupBookingCreateView,
    StudentBookingInvitationView,
    StudentRoommateGroupListView,
    StudentRoommateGroupFormView
)


app_name = "bookings"

urlpatterns = [
    path("", StudentBookingListView.as_view(), name="student_booking_list"),
    path("new/", StudentBookingCreateView.as_view(), name="student_booking_create"),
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
        "staff/buildings/<str:building_pk>/",
        StaffBookingQueueView.as_view(),
        name="staff_booking_queue",
    ),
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
    path(
        "staff/buildings/<str:building_pk>/<str:pk>/confirm-group/",
        StaffGroupBookingConfirmView.as_view(),
        name="staff_booking_confirm_group",
    ),
        path(
        "group/new/",
        StudentGroupBookingCreateView.as_view(),
        name="student_group_booking_create",
    ),
    path(
        "<str:pk>/invitation/",
        StudentBookingInvitationView.as_view(),
        name="student_booking_invitation",
    ),
    
]