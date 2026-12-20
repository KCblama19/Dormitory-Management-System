"""
URL configuration for the profiles application.

I organize routes by resource to keep student management, staff
management, academic years, enrollments, and campus assignments
independent.

Each resource has a distinct URL path so that Django resolves
requests to the intended view without routing conflicts.
"""

from django.urls import path

from apps.profiles.bulk_import import views as import_views
from apps.profiles.academic_catalog import import_views as catalog_import_views
from apps.profiles.views.student.history_review import review_history
from apps.profiles.views.student.building_placement import building_placements

# Academic year views
from apps.profiles.views.student.academic_year_views import (
    AcademicYearListView,
    AcademicYearCreateView,
    AcademicYearStatusView,
    AcademicYearUpdateView,
    AcademicYearDeleteView,
)

# Student views
from apps.profiles.views.student.student_views import (
    StudentCreateView,
    StudentAcademicReferenceView,
    StudentDetailView,
    StudentEligibilityView,
    StudentListView,
    StudentSelfView,
    StudentStatusView,
    StudentUpdateView,
    StudentAdmissionConfirmationView,
    StudentDeleteView,
)

# Staff views
from apps.profiles.views.staff.staff_views import (
    StaffSelfView,
    StaffCreateView,
    StaffDetailView,
    StaffListView,
    StaffPlacementView,
    StaffRoleView,
    StaffStatusView,
    StaffUpdateView,
    StaffDeleteView,
)

# Enrollment views
from apps.profiles.views.student.enrollment_views import (
    EnrollmentCreateView,
    EnrollmentProgressionView,
    EnrollmentDetailView,
    EnrollmentEndView,
    EnrollmentListView,
    EnrollmentStatusView,
    EnrollmentUpdateView,
)

# Campus assignment views
from apps.profiles.views.student.campus_assignment_views import (
    CampusArrivalView,
    CampusAssignmentCreateView,
    CampusAssignmentDetailView,
    CampusAssignmentEndView,
    CampusAssignmentListView,
    CampusAssignmentTransferView,
)

# Academic Catalog views
from apps.profiles.academic_catalog.degree_views import (
    DegreeCreateView,
    DegreeDeleteView,
    DegreeListView,
    DegreeStatusView,
    DegreeUpdateView,
)

from apps.profiles.academic_catalog.department_views import (
    DepartmentCreateView,
    DepartmentDeleteView,
    DepartmentListView,
    DepartmentStatusView,
    DepartmentUpdateView,
)

from apps.profiles.academic_catalog.major_views import (
    MajorCreateView,
    MajorDeleteView,
    MajorListView,
    MajorStatusView,
    MajorUpdateView,
)

from apps.profiles.academic_catalog.program_views import (
    ProgramCreateView,
    ProgramDeleteView,
    ProgramListView,
    ProgramStatusView,
    ProgramUpdateView,
)

# Provisioning views
from apps.profiles.provisioning.views import (
    StaffCredentialReissueView,
    StudentCredentialReissueView,
)


app_name = "profiles"


urlpatterns = [
    path("academic-catalog/import/<str:kind>/", catalog_import_views.catalog_import, name="catalog-import"),
    path("academic-catalog/import/<str:kind>/template/<str:file_format>/",
         catalog_import_views.catalog_template, name="catalog-import-template"),
    path("students/<int:pk>/academic-information/", StudentAcademicReferenceView.as_view(), name="student-academic-reference"),
    path("students/<int:pk>/building-placements/", building_placements, name="student-building-placements"),
    path("academic-history/review/", review_history, name="history-review"),
    path("imports/", import_views.history, name="import-history"),
    path("imports/start/students/", import_views.upload, name="import-start-students"),
    path("imports/new/<str:kind>/", import_views.configure, name="import-configure"),
    path("imports/options/<uuid:upload_id>/", import_views.configure, name="import-draft-options"),
    path("imports/upload/<uuid:upload_id>/", import_views.upload, name="import-upload"),
    path("imports/map/<uuid:upload_id>/", import_views.map_roster, name="import-map"),
    path("imports/match/<uuid:upload_id>/", import_views.match_locations, name="import-match"),
    path(
        "imports/templates/<str:kind>/<str:file_format>/",
        import_views.template_download, name="import-template",
    ),
    path("imports/<uuid:batch_id>/", import_views.detail, name="import-detail"),
    path("imports/<uuid:batch_id>/actions/<str:action>/", import_views.batch_action,
         name="import-action"),
    path("imports/<uuid:batch_id>/reports/<str:report_type>/", import_views.report,
         name="import-report"),
    path("imports/<uuid:batch_id>/credentials/", import_views.credentials,
         name="import-credentials"),

    # =========================================================
    # ACADEMIC YEAR MANAGEMENT
    # =========================================================

    # I use a separate academic-years prefix to distinguish
    # institutional calendar management from student records.

    path(
        "academic-years/",
        AcademicYearListView.as_view(),
        name="academic-year-list",
    ),
    path(
        "academic-years/create/",
        AcademicYearCreateView.as_view(),
        name="academic-year-create",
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
    path(
        "academic-years/<int:pk>/delete/",
        AcademicYearDeleteView.as_view(),
        name="academic-year-delete",
    ),
    
    # =========================================================
    # DEGREE MANAGEMENT
    # =========================================================

    path(
        "degrees/",
        DegreeListView.as_view(),
        name="degree-list",
    ),
    path(
        "degrees/new/",
        DegreeCreateView.as_view(),
        name="degree-create",
    ),
    path(
        "degrees/<int:pk>/edit/",
        DegreeUpdateView.as_view(),
        name="degree-update",
    ),
    path(
        "degrees/<int:pk>/activate/",
        DegreeStatusView.as_view(action="activate"),
        name="degree-activate",
    ),
    path(
        "degrees/<int:pk>/deactivate/",
        DegreeStatusView.as_view(action="deactivate"),
        name="degree-deactivate",
    ),
    path(
        "degrees/<int:pk>/delete/",
        DegreeDeleteView.as_view(),
        name="degree-delete",
    ),
    
    # =========================================================
    # DEPARTMENT MANAGEMENT
    # =========================================================

    path(
        "departments/",
        DepartmentListView.as_view(),
        name="department-list",
    ),
    path(
        "departments/new/",
        DepartmentCreateView.as_view(),
        name="department-create",
    ),
    path(
        "departments/<int:pk>/edit/",
        DepartmentUpdateView.as_view(),
        name="department-update",
    ),
    path(
        "departments/<int:pk>/activate/",
        DepartmentStatusView.as_view(action="activate"),
        name="department-activate",
    ),
    path(
        "departments/<int:pk>/deactivate/",
        DepartmentStatusView.as_view(action="deactivate"),
        name="department-deactivate",
    ),
    path(
        "departments/<int:pk>/delete/",
        DepartmentDeleteView.as_view(),
        name="department-delete",
    ),
    
    # =========================================================
    # MAJOR MANAGEMENT
    # =========================================================

    path(
        "majors/",
        MajorListView.as_view(),
        name="major-list",
    ),
    path(
        "majors/new/",
        MajorCreateView.as_view(),
        name="major-create",
    ),
    path(
        "majors/<int:pk>/edit/",
        MajorUpdateView.as_view(),
        name="major-update",
    ),
    path(
        "majors/<int:pk>/activate/",
        MajorStatusView.as_view(action="activate"),
        name="major-activate",
    ),
    path(
        "majors/<int:pk>/deactivate/",
        MajorStatusView.as_view(action="deactivate"),
        name="major-deactivate",
    ),
    path(
        "majors/<int:pk>/delete/",
        MajorDeleteView.as_view(),
        name="major-delete",
    ),
    
    # =========================================================
    # PROGRAM MANAGEMENT
    # =========================================================

    path(
        "programs/",
        ProgramListView.as_view(),
        name="program-list",
    ),
    path(
        "programs/new/",
        ProgramCreateView.as_view(),
        name="program-create",
    ),
    path(
        "programs/<int:pk>/edit/",
        ProgramUpdateView.as_view(),
        name="program-update",
    ),
    path(
        "programs/<int:pk>/activate/",
        ProgramStatusView.as_view(action="activate"),
        name="program-activate",
    ),
    path(
        "programs/<int:pk>/deactivate/",
        ProgramStatusView.as_view(action="deactivate"),
        name="program-deactivate",
    ),
    path(
        "programs/<int:pk>/delete/",
        ProgramDeleteView.as_view(),
        name="program-delete",
    ),

    # =========================================================
    # STUDENT MANAGEMENT
    # =========================================================

    # I preserve the existing student routes because students
    # are already the default resource of the profiles application.

    path(
        "",
        StudentListView.as_view(),
        name="student-list",
    ),
    path(
        "me/",
        StudentSelfView.as_view(),
        name="student-self",
    ),
    path(
        "new/",
        StudentCreateView.as_view(),
        name="student-create",
    ),
    path(
        "<int:pk>/",
        StudentDetailView.as_view(),
        name="student-detail",
    ),
    path(
        "<int:pk>/edit/",
        StudentUpdateView.as_view(),
        name="student-update",
    ),
    path(
        "<int:pk>/eligibility/",
        StudentEligibilityView.as_view(),
        name="student-eligibility",
    ),
        path(
        "<int:pk>/delete/",
        StudentDeleteView.as_view(),
        name="student-delete",
    ),

    # Student admission operations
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
        "<int:pk>/admission/<str:action>/confirm/",
        StudentAdmissionConfirmationView.as_view(),
        name="student-admission-confirm",
    ),
    path(
        "<int:pk>/reissue-credentials/",
        StudentCredentialReissueView.as_view(),
        name="student-reissue-credentials",
    ),

    # Student account operations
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

    # =========================================================
    # STAFF MANAGEMENT
    # =========================================================

    # I namespace staff paths under staff/ so they cannot
    # accidentally resolve to student or enrollment views.

    path(
        "staff/",
        StaffListView.as_view(),
        name="staff-list",
    ),
    path(
        "staff/me/",
        StaffSelfView.as_view(),
        name="staff-self",
    ),
    path(
        "staff/new/",
        StaffCreateView.as_view(),
        name="staff-create",
    ),
    path(
        "staff/<int:pk>/",
        StaffDetailView.as_view(),
        name="staff-detail",
    ),
    path(
        "staff/<int:pk>/edit/",
        StaffUpdateView.as_view(),
        name="staff-update",
    ),
    path(
        "staff/<int:pk>/role/",
        StaffRoleView.as_view(),
        name="staff-role",
    ),

    # Building placement operations
    path(
        "staff/<int:pk>/assign/",
        StaffPlacementView.as_view(
            action="assign",
            extra_context={"title": "Assign staff"},
        ),
        name="staff-assign",
    ),
    path(
        "staff/<int:pk>/transfer/",
        StaffPlacementView.as_view(
            action="transfer",
            extra_context={"title": "Transfer staff"},
        ),
        name="staff-transfer",
    ),

    # Staff status operations
    path(
        "staff/<int:pk>/activate/",
        StaffStatusView.as_view(action="activate"),
        name="staff-activate",
    ),
    path(
        "staff/<int:pk>/deactivate/",
        StaffStatusView.as_view(action="deactivate"),
        name="staff-deactivate",
    ),
        path(
        "staff/<int:pk>/suspend/",
        StaffStatusView.as_view(action="suspend"),
        name="staff-suspend",
    ),
    path(
        "staff/<int:pk>/restore/",
        StaffStatusView.as_view(action="restore"),
        name="staff-restore",
    ),
    path(
        "staff/<int:pk>/delete/",
        StaffDeleteView.as_view(),
        name="staff-delete",
    ),
    path(
        "staff/<int:pk>/reissue-credentials/",
        StaffCredentialReissueView.as_view(),
        name="staff-reissue-credentials",
    ),

    # =========================================================
    # ENROLLMENT MANAGEMENT
    # =========================================================

    # I keep enrollment records independent of student profile
    # routes because a student can have multiple enrollments.

    path(
        "enrollments/",
        EnrollmentListView.as_view(),
        name="enrollment-list",
    ),
    path(
        "enrollments/new/",
        EnrollmentCreateView.as_view(),
        name="enrollment-create",
    ),
    path(
        "students/<int:student_pk>/enrollments/new/",
        EnrollmentCreateView.as_view(),
        name="student-enrollment-create",
    ),
    path(
        "enrollments/<int:pk>/progress/",
        EnrollmentProgressionView.as_view(),
        name="enrollment-progress",
    ),
    path(
        "enrollments/<int:pk>/",
        EnrollmentDetailView.as_view(),
        name="enrollment-detail",
    ),
    path(
        "enrollments/<int:pk>/edit/",
        EnrollmentUpdateView.as_view(),
        name="enrollment-update",
    ),

    # Enrollment status operations
    path(
        "enrollments/<int:pk>/activate/",
        EnrollmentStatusView.as_view(action="activate"),
        name="enrollment-activate",
    ),
    path(
        "enrollments/<int:pk>/suspend/",
        EnrollmentStatusView.as_view(action="suspend"),
        name="enrollment-suspend",
    ),
    path(
        "enrollments/<int:pk>/defer/",
        EnrollmentStatusView.as_view(action="defer"),
        name="enrollment-defer",
    ),
    path(
        "enrollments/<int:pk>/set-primary/",
        EnrollmentStatusView.as_view(action="set-primary"),
        name="enrollment-set-primary",
    ),
    path(
        "enrollments/<int:pk>/complete/",
        EnrollmentEndView.as_view(action="complete"),
        name="enrollment-complete",
    ),
    path(
        "enrollments/<int:pk>/withdraw/",
        EnrollmentEndView.as_view(action="withdraw"),
        name="enrollment-withdraw",
    ),

    # =========================================================
    # CAMPUS ASSIGNMENT MANAGEMENT
    # =========================================================

    # I separate academic campus placement from accommodation
    # assignments because they represent different domain concepts.

    path(
        "campus-assignments/",
        CampusAssignmentListView.as_view(),
        name="campus-assignment-list",
    ),
    path(
        "campus-assignments/new/",
        CampusAssignmentCreateView.as_view(),
        name="campus-assignment-create",
    ),
    path(
        "students/<int:student_pk>/campus-assignments/new/",
        CampusAssignmentCreateView.as_view(),
        name="student-campus-assignment-create",
    ),
    path(
        "campus-assignments/<int:pk>/",
        CampusAssignmentDetailView.as_view(),
        name="campus-assignment-detail",
    ),
    path(
        "campus-assignments/<int:pk>/transfer/",
        CampusAssignmentTransferView.as_view(),
        name="campus-assignment-transfer",
    ),
    path(
        "campus-assignments/<int:pk>/end/",
        CampusAssignmentEndView.as_view(),
        name="campus-assignment-end",
    ),
    path(
        "campus-assignments/<int:pk>/arrival/",
        CampusArrivalView.as_view(),
        name="campus-assignment-arrival",
    ),
]
