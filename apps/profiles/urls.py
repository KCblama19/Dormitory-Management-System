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

# ENROLLMENT VIEWS
from apps.profiles.views.student.enrollment_views import (
    EnrollmentCreateView,
    EnrollmentDetailView,
    EnrollmentEndView,
    EnrollmentListView,
    EnrollmentStatusView,
    EnrollmentUpdateView,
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
]
