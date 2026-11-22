"""Import the nested models during Django's normal model loading phase."""

from apps.profiles.staff.models.staff_models import Staff
from apps.profiles.student.models.academic_year import AcademicYear
from apps.profiles.student.models.campus_assignment import StudentAssignCampus
from apps.profiles.student.models.degree import Degree
from apps.profiles.student.models.department import Department
from apps.profiles.student.models.enrollment import StudentEnrollment
from apps.profiles.student.models.major import Major
from apps.profiles.student.models.program import Program
from apps.profiles.student.models.student_models import Student

__all__ = [
    "AcademicYear",
    "Degree",
    "Department",
    "Major",
    "Program",
    "Staff",
    "Student",
    "StudentAssignCampus",
    "StudentEnrollment",
]
