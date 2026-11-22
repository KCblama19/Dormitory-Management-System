from django.urls import path

# ACADEMIC YEAR VIEWS
from apps.profiles.views.student.academic_year_views import (
    AcademicYearListView,
    AcademicYearCreateView,
    AcademicYearStatusView,
    AcademicYearUpdateView,
)

# STUDENT VIEWS
from apps.profiles.views.student.student_views import (
    StudentCreateView,
    StudentDetailView,
    StudentEligibilityView,
    StudentListView,
    StudentSelfView,
    StudentStatusView,
    StudentUpdateView,
)

# STAFF VIEWS
from apps.profiles.views.staff.staff_views import (
    StaffCreateView,
    StaffDetailView,
    StaffListView,
    StaffPlacementView,
    StaffRoleView,
    StaffStatusView,
    StaffUpdateView,
)

# ENROLLMENT VIEWS
from apps.profiles.views.student.enrollment_views import (
    EnrollmentCreateView,
    EnrollmentDetailView,
    EnrollmentEndView,
    EnrollmentListView,
    EnrollmentStatusView,
    EnrollmentUpdateView,
)

# CAMPUS ASSIGNMENT VIES
from apps.profiles.views.student.campus_assignment_views import (
    CampusArrivalView,
    CampusAssignmentCreateView,
    CampusAssignmentDetailView,
    CampusAssignmentEndView,
    CampusAssignmentListView,
    CampusAssignmentTransferView,
)

app_name = "profiles"

urlpatterns = [
    path(
        "academic-years/", 
        AcademicYearListView.as_view(),
        name="academic_year_list",
    ),
    path(
        "academic-years/create",
        AcademicYearCreateView.as_view(),
        name="academic_year_create",
    ),
    path(
        "academic-years/<int:pk>/edit/",
        AcademicYearUpdateView.as_view(),
        name="academic-year-update",
    ),
    path(
        "academic-years/<int:pk>/activate/",
        AcademicYearStatusView.as_view(action="activate"),
        name="academic-year-activate",
    ),
    path(
        "academic-years/<int:pk>/deactivate/",
        AcademicYearStatusView.as_view(action="deactivate"),
        name="academic-year-deactivate",
    ),
    path(
        "academic-years/<int:pk>/set-current/",
        AcademicYearStatusView.as_view(action="set-current"),
        name="academic-year-set-current",
    ),
    
    # STUDENT URLS
    path("", StudentListView.as_view(), name="student-list"),
    path("me/", StudentSelfView.as_view(), name="student-self"),
    path("new/", StudentCreateView.as_view(), name="student-create"),
    path("<int:pk>/", StudentDetailView.as_view(), name="student-detail"),
    path("<int:pk>/edit/", StudentUpdateView.as_view(), name="student-update"),
    path("<int:pk>/eligibility/", StudentEligibilityView.as_view(), name="student-eligibility"),
    path(
        "<int:pk>/accept/",
        StudentStatusView.as_view(action="accept"),
        name="student-accept",
    ),
    path(
        "<int:pk>/reject/",
        StudentStatusView.as_view(action="reject"),
        name="student-reject",
    ),
    path(
        "<int:pk>/withdraw/",
        StudentStatusView.as_view(action="withdraw"),
        name="student-withdraw",
    ),
    path(
        "<int:pk>/account/activate/",
        StudentStatusView.as_view(action="activate-account"),
        name="student-activate-account",
    ),
    path(
        "<int:pk>/account/deactivate/",
        StudentStatusView.as_view(action="deactivate-account"),
        name="student-deactivate-account",
    ),
    path(
        "<int:pk>/account/suspend/",
        StudentStatusView.as_view(action="suspend-account"),
        name="student-suspend-account",
    ),
    path(
        "<int:pk>/account/restore/",
        StudentStatusView.as_view(action="restore-account"),
        name="student-restore-account",
    ),
    
    # STAFF URLS
    
    path("", StaffListView.as_view(), name="staff-list"),
    path("new/", StaffCreateView.as_view(), name="staff-create"),
    path("<int:pk>/", StaffDetailView.as_view(), name="staff-detail"),
    path("<int:pk>/edit/", StaffUpdateView.as_view(), name="staff-update"),
    path("<int:pk>/role/", StaffRoleView.as_view(), name="staff-role"),
    path(
        "<int:pk>/assign/",
        StaffPlacementView.as_view(action="assign", extra_context={"title": "Assign staff"}),
        name="staff-assign",
    ),
    path(
        "<int:pk>/transfer/",
        StaffPlacementView.as_view(action="transfer", extra_context={"title": "Transfer staff"}),
        name="staff-transfer",
    ),
    path(
        "<int:pk>/activate/",
        StaffStatusView.as_view(action="activate"),
        name="staff-activate",
    ),
    path(
        "<int:pk>/deactivate/",
        StaffStatusView.as_view(action="deactivate"),
        name="staff-deactivate",
    ),
    
    # ENROLLMENT URL
    path("", EnrollmentListView.as_view(), name="enrollment-list"),
    path("new/", EnrollmentCreateView.as_view(), name="enrollment-create"),
    path("<int:pk>/", EnrollmentDetailView.as_view(), name="enrollment-detail"),
    path("<int:pk>/edit/", EnrollmentUpdateView.as_view(), name="enrollment-update"),
    path(
        "<int:pk>/activate/",
        EnrollmentStatusView.as_view(action="activate"),
        name="enrollment-activate",
    ),
    path(
        "<int:pk>/suspend/",
        EnrollmentStatusView.as_view(action="suspend"),
        name="enrollment-suspend",
    ),
    path(
        "<int:pk>/defer/",
        EnrollmentStatusView.as_view(action="defer"),
        name="enrollment-defer",
    ),
    path(
        "<int:pk>/set-primary/",
        EnrollmentStatusView.as_view(action="set-primary"),
        name="enrollment-set-primary",
    ),
    path(
        "<int:pk>/complete/",
        EnrollmentEndView.as_view(action="complete"),
        name="enrollment-complete",
    ),
    path(
        "<int:pk>/withdraw/",
        EnrollmentEndView.as_view(action="withdraw"),
        name="enrollment-withdraw",
    ),
    
    # CAMPUS ASSIGNMENT
    path("", CampusAssignmentListView.as_view(), name="campus-assignment-list"),
    path("new/", CampusAssignmentCreateView.as_view(), name="campus-assignment-create"),
    path("<int:pk>/", CampusAssignmentDetailView.as_view(), name="campus-assignment-detail"),
    path(
        "<int:pk>/transfer/",
        CampusAssignmentTransferView.as_view(),
        name="campus-assignment-transfer",
    ),
    path("<int:pk>/end/", CampusAssignmentEndView.as_view(), name="campus-assignment-end"),
    path("<int:pk>/arrival/", CampusArrivalView.as_view(), name="campus-assignment-arrival"),
]
