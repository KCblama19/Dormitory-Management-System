
"""
Central model registry for the Profiles application.

Django imports this module during application initialization.
The domain models remain organized in their respective packages.
"""

from apps.profiles.student.models.building_placement import StudentBuildingPlacement
from apps.profiles.student.models.academic_reference import StudentAcademicReference
from apps.profiles.student.models.history_review import AcademicHistoryReview
from apps.profiles.student.models import (
    AcademicYear,
    Degree,
    Department,
    Major,
    Program,
    Staff,
    Student,
    StudentAssignCampus,
    StudentEnrollment,
)

from apps.profiles.bulk_import.models import (
    ImportBatch,
    ImportBatchRow,
    ImportUpload,
    ImportCredentialDownload,
    ImportCredential,
)


__all__ = [
    "AcademicYear",
    "AcademicHistoryReview",
    "Degree",
    "Department",
    "ImportBatch",
    "ImportBatchRow",
    "ImportUpload",
    "ImportCredentialDownload",
    "ImportCredential",
    "Major",
    "Program",
    "Staff",
    "Student",
    "StudentAcademicReference",
    "StudentAssignCampus",
    "StudentBuildingPlacement",
    "StudentEnrollment",
]
