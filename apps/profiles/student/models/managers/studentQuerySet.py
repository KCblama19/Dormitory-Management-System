from django.db import models

class StudentQueryset(models.QuerySet):
    """
    Queryset methods for student
    
    These methods represents reusable database
    queries that can be use for a student
    
    Business operations such as changing
    eligibility, suspending a student, or assigning a
    student, etc to a campus have been placed in the 
    services 
    """
    def with_user(self):
        """
        Return the User connected to this student profile
        and their assignCampus information
        """
        return self.select_related(
            "user", "gender"
        )
        
    
    def active(self):
        """
        Return students whose user accounts are
        active.
        
        This does not mean the student is 
        academically active or housing eligible.
        It only checks the associated user account status
        """
        return self.filter(
            user__accountStatus="ACTIVE",
            user__is_active=True,)
    
    def admitted(self):
        """
        Return students who have been accepted
        by the university
        """
        return self.filter(admission_status="ACCEPTED")
    
    def eligible(self):
        """
        Return students currently marked as eligible
        for accommodation
        """
        return self.filter(eligibility_status="ELIGIBLE")
    
    def ineligible(self):
        """
        Return students currently marked as 
        ineligible for accommodation
        """
        return self.filter(eligibility_status="INELIGIBLE")
    
    def pending_eligibility(self):
        """
        Return students whose accommodation eligibility
        has not been determined 
        """
        return self.filter(eligibility_status="PENDING")
    
    def suspended(self):
        """
        Return students whose accommodation eligibility
        has been suspended
        """
        return self.filter(eligibility_status="SUSPENDED")
    
    def with_active_enrollment(self):
        """
        Return students with at least one active 
        enrollment
        
        Distinct is used because a student can have
        multiple enrollment records that may otherwise 
        produce duplicate rows
        """
        return self.filter(
            enrollments__enrollment_status="ACTIVE"
        ).distinct()
        
    def with_active_campus(self):
        """
        Return students with an active campus 
        assignment
        """
        return self.filter(
            campus_assignments__status="ACTIVE"
        )
        
    def ready_for_accommodation(self):
        """
        Return students satisfying the basic pre-booking
        conditions
        
        This is NOT a complete booking authorization
        check. Booking-period rules and booking rules
        belong are in the booking service.
        
        Current foundation/basic requirement
        
        - active user account
        - accepted admission
        - eligible for accommodation
        - active enrollment
        - active campus assignment
        """
        return (
            self.active()
            .admitted()
            .eligible()
            .with_active_enrollment()
            .with_active_campus()
        )
        
    def for_campus(self, campus):
        """Return students with an active assignment to the given campus."""
        
        campus_id = getattr(campus, "pk", campus)
        return self.filter(
            campus_assignments__campus_id=campus_id,
            campus_assignments__status="ACTIVE",
        ).distinct()

    def for_academic_year(self, academic_year):
        """Return students with an active assignment in the given year."""
        
        academic_year_id = getattr(academic_year, "pk", academic_year)
        return self.filter(
            campus_assignments__academic_year_id=academic_year_id,
            campus_assignments__status="ACTIVE",
        ).distinct()
        
    def search(self, term: str, *, include_username: bool = True):
        """
        Search students using institutional identifiers and names.

        Each search word must match at least one searchable field.
        This supports queries such as a student's full name rather
        than requiring the name to exist in a single database column.

        Internal usernames remain searchable for existing callers,
        but the administrative directory can exclude them.
        """

        students = self

        for word in term.split():
            conditions = (
                models.Q(student_id__icontains=word)
                | models.Q(first_name__icontains=word)
                | models.Q(middle_name__icontains=word)
                | models.Q(last_name__icontains=word)
                | models.Q(user__email__icontains=word)
            )

            if include_username:
                conditions |= models.Q(
                    user__username__icontains=word,
                )

            students = students.filter(conditions)

        return students.distinct()            
        
    def with_directory_context(self):
        """
        Load the relationships required by the student directory.

        Only the current academic year's primary active enrollment
        and active campus assignment are included.

        Filtered prefetches avoid executing separate relationship
        queries for every student displayed in the directory.
        """

        # Local imports avoid circular dependencies because the
        # related models also belong to the profiles application.
        from apps.profiles.student.models.enrollment import (
            StudentEnrollment,
        )
        from apps.profiles.student.models.campus_assignment import (
            StudentAssignCampus,
        )

        enrollments = StudentEnrollment.objects.filter(
            academic_year__is_current=True,
            enrollment_status=StudentEnrollment.EnrollmentStatus.ACTIVE,
            is_primary=True,
        ).select_related(
            "program",
            "program__degree",
            "program__major",
            "academic_year",
        ).order_by("-start_date", "pk")

        campus_assignments = StudentAssignCampus.objects.filter(
            academic_year__is_current=True,
            status=StudentAssignCampus.AssignmentStatus.ACTIVE,
        ).select_related(
            "campus",
            "academic_year",
        ).order_by("-start_date", "pk")

        return self.with_user().prefetch_related(
            models.Prefetch(
                "enrollments",
                queryset=enrollments,
                to_attr="directory_enrollments",
            ),
            models.Prefetch(
                "campus_assignments",
                queryset=campus_assignments,
                to_attr="directory_campus_assignments",
            ),
        )  
           