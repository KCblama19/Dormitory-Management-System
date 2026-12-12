"""Integration tests between student lifecycle and accommodation assignments."""

from datetime import date, timedelta
from django.urls import reverse

from django.db import transaction
from django.test import TestCase
from django.utils import timezone

from apps.accounts.models import User
from apps.profiles.student.models.academic_year import AcademicYear
from apps.profiles.student.models.campus_assignment import StudentAssignCampus
from apps.profiles.student.models.enrollment import StudentEnrollment
from apps.profiles.student.models.program import Program
from apps.accommodations.models import (
    Bed,
    BedConfiguration,
    Building,
    Campus,
    Floor,
    Room,
)
from apps.assignments.models.allocation_request import AllocationRequest
from apps.assignments.models.allocation_request_member import (
    AllocationRequestMember,
)
from apps.assignments.models.assignment import Assignment
from apps.assignments.services.assignment_service import AssignmentService
from apps.core.exceptions import ConflictError
from apps.core.models.gender_model import Gender
from apps.profiles.student.models.student_models import Student
from apps.profiles.student.services.student_service import StudentService
from apps.university.models import University

from apps.profiles.bulk_import.tabular import ImportRow
from apps.profiles.bulk_import.updates import (
    apply_profile_update,
    plan_profile_update,
)
from apps.profiles.bulk_import.academic_updates import (
    apply_academic_update,
    plan_academic_update,
)
from apps.profiles.student.services.campus_assignment_service import (
    CampusAssignmentService,
)
from apps.profiles.student.services.enrollment_service import (
    EnrollmentService,
)

class StudentAssignmentIntegrationTests(TestCase):
    """Verify lifecycle changes against real accommodation records."""

    @classmethod
    def setUpTestData(cls):

        cls.admin = User.objects.create_superuser(
            email="assignment-review@example.com",
            password="AssignmentReviewPassword123!",
        )

        cls.gender, _ = Gender.objects.get_or_create(
            code="M",
            defaults={"name": "Male"},
        )

        cls.student = cls.create_student("REVIEW001")
        cls.other_student = cls.create_student("REVIEW002")

        university = University.objects.create(
            code="UNI",
            name="Test University",
        )

        campus = Campus.objects.create(
            university=university,
            code="MAIN",
            name="Main Campus",
            address="University Road",
            city="Taiyuan",
            province="Shanxi",
            country="CN",
            timezone="Asia/Shanghai",
        )

        configuration = BedConfiguration.objects.create(
            name="Two-bed room",
            bed_count=2,
        )

        cls.building = Building.objects.create(
            campus=campus,
            building_number="1",
            name="International Dormitory",
            code="DORM1",
            student_population=Building.StudentPopulation.INTERNATIONAL,
            gender_policy=Building.GenderPolicy.MALE_ONLY,
            allocation_strategy=Building.AllocationStrategy.AUTOMATIC,
            max_floors=1,
            default_bed_configuration=configuration,
        )

        floor = Floor.objects.create(
            building=cls.building,
            floor_number=1,
            max_rooms_per_floor=1,
        )

        room = Room.objects.create(
            floor=floor,
            position=1,
        )

        cls.bed = Bed.objects.create(room=room, position=1)
        cls.other_bed = Bed.objects.create(room=room, position=2)

        now = timezone.now()

        # Historical occupancy must remain untouched when a new
        # administrative eligibility decision affects this student.
        cls.historical_assignment = cls.create_assignment(
            student=cls.student,
            bed=cls.bed,
            status=Assignment.Status.CHECKED_OUT,
            actual_check_in=now - timedelta(days=30),
            actual_check_out=now - timedelta(days=10),
        )

        cls.reservation = cls.create_assignment(
            student=cls.student,
            bed=cls.bed,
            status=Assignment.Status.RESERVED,
        )

        cls.occupied_assignment = cls.create_assignment(
            student=cls.other_student,
            bed=cls.other_bed,
            status=Assignment.Status.CHECKED_IN,
            actual_check_in=now,
        )

    @classmethod
    def create_student(cls, student_id):
        """Create an administratively eligible student."""

        user = User.objects.create_student(
            date_of_birth=date(2003, 4, 8),
        )

        return Student.objects.create(
            user=user,
            student_id=student_id,
            first_name="Test",
            last_name="Student",
            gender=cls.gender,
            nationality="LR",
            admission_status=Student.AdmissionStatus.ACCEPTED,
            eligibility_status=Student.EligibilityStatus.ELIGIBLE,
        )

    @classmethod
    def create_assignment(cls, *, student, bed, status, **extra):
        """
        Construct a valid allocation-origin assignment fixture.

        These fixtures isolate lifecycle review behavior. They do not
        attempt to test the allocation algorithm itself.
        """

        today = timezone.localdate()
        now = timezone.now()

        request = AllocationRequest.objects.create(
            request_type=AllocationRequest.RequestType.INDIVIDUAL,
            source=AllocationRequest.Source.ADMINISTRATIVE,
            allocation_strategy=(
                AllocationRequest.AllocationStrategy.AUTOMATIC
            ),
            status=AllocationRequest.Status.COMPLETED,
            building=cls.building,
            requested_by=cls.admin,
            decided_by=cls.admin,
            decided_at=now,
            expected_check_in=today,
            check_in_deadline=today + timedelta(days=3),
        )

        member = AllocationRequestMember.objects.create(
            allocation_request=request,
            student=student,
            assigned_bed=bed,
            status=AllocationRequestMember.Status.ALLOCATED,
            resolved_at=now,
        )

        assignment = Assignment(
            student=student,
            bed=bed,
            allocation_member=member,
            status=status,
            expected_check_in=today,
            check_in_deadline=today + timedelta(days=3),
            **extra,
        )

        assignment.full_clean()
        assignment.save()

        return assignment

    def test_withdrawal_flags_reservation_without_releasing_bed(self):

        original_bed_id = self.reservation.bed_id

        StudentService.withdraw_student(
            actor=self.admin,
            student=self.student,
        )

        self.student.refresh_from_db()
        self.reservation.refresh_from_db()
        self.historical_assignment.refresh_from_db()
        self.occupied_assignment.refresh_from_db()

        self.assertEqual(
            self.student.admission_status,
            Student.AdmissionStatus.WITHDRAWN,
        )

        self.assertEqual(
            self.reservation.review_status,
            Assignment.ReviewStatus.PENDING,
        )

        self.assertEqual(
            self.reservation.status,
            Assignment.Status.RESERVED,
        )

        self.assertEqual(
            self.reservation.bed_id,
            original_bed_id,
        )

        # Neither historical records nor another student's
        # accommodation should be modified by this operation.
        self.assertEqual(
            self.historical_assignment.status,
            Assignment.Status.CHECKED_OUT,
        )

        self.assertEqual(
            self.historical_assignment.review_status,
            Assignment.ReviewStatus.NOT_REQUIRED,
        )

        self.assertEqual(
            self.occupied_assignment.review_status,
            Assignment.ReviewStatus.NOT_REQUIRED,
        )

    def test_eligibility_loss_flags_occupied_assignment(self):

        original_check_in = self.occupied_assignment.actual_check_in
        original_bed_id = self.occupied_assignment.bed_id

        StudentService.set_eligibility(
            actor=self.admin,
            student=self.other_student,
            eligibility_status=Student.EligibilityStatus.INELIGIBLE,
        )

        self.occupied_assignment.refresh_from_db()

        self.assertEqual(
            self.occupied_assignment.review_status,
            Assignment.ReviewStatus.PENDING,
        )

        self.assertEqual(
            self.occupied_assignment.status,
            Assignment.Status.CHECKED_IN,
        )

        self.assertEqual(
            self.occupied_assignment.actual_check_in,
            original_check_in,
        )

        self.assertEqual(
            self.occupied_assignment.bed_id,
            original_bed_id,
        )

        self.assertIsNone(
            self.occupied_assignment.actual_check_out,
        )

    def test_population_correction_flags_assignment_review(self):

        StudentService.update_profile(
            actor=self.admin,
            student=self.student,
            nationality="CN",
            bio=self.student.bio,
        )

        self.student.refresh_from_db()
        self.reservation.refresh_from_db()

        self.assertEqual(self.student.nationality.code, "CN")

        self.assertEqual(
            self.reservation.review_status,
            Assignment.ReviewStatus.PENDING,
        )

        self.assertEqual(
            self.reservation.status,
            Assignment.Status.RESERVED,
        )

    def test_repeated_ineligibility_preserves_existing_review_decision(self):

        StudentService.set_eligibility(
            actor=self.admin,
            student=self.student,
            eligibility_status=Student.EligibilityStatus.INELIGIBLE,
        )

        # Represent a review already resolved by authorized staff.
        reviewed_at = timezone.now()

        Assignment.objects.filter(pk=self.reservation.pk).update(
            review_status=Assignment.ReviewStatus.APPROVED,
            reviewed_by=self.admin,
            reviewed_at=reviewed_at,
        )

        StudentService.set_eligibility(
            actor=self.admin,
            student=self.student,
            eligibility_status=Student.EligibilityStatus.INELIGIBLE,
        )

        self.reservation.refresh_from_db()

        self.assertEqual(
            self.reservation.review_status,
            Assignment.ReviewStatus.APPROVED,
        )

        self.assertEqual(
            self.reservation.reviewed_at,
            reviewed_at,
        )

        self.assertEqual(
            self.reservation.reviewed_by_id,
            self.admin.pk,
        )

    def test_profile_and_assignment_review_roll_back_together(self):

        class RollbackRequested(Exception):
            """Deliberately abort the enclosing transaction."""

        with self.assertRaises(RollbackRequested):

            with transaction.atomic():

                StudentService.withdraw_student(
                    actor=self.admin,
                    student=self.student,
                )

                self.student.refresh_from_db()
                self.reservation.refresh_from_db()

                # Verify that both changes occurred before rollback.
                self.assertEqual(
                    self.student.admission_status,
                    Student.AdmissionStatus.WITHDRAWN,
                )

                self.assertEqual(
                    self.reservation.review_status,
                    Assignment.ReviewStatus.PENDING,
                )

                raise RollbackRequested

        self.student.refresh_from_db()
        self.reservation.refresh_from_db()

        self.assertEqual(
            self.student.admission_status,
            Student.AdmissionStatus.ACCEPTED,
        )

        self.assertEqual(
            self.reservation.review_status,
            Assignment.ReviewStatus.NOT_REQUIRED,
        )

    # ---------------------------------------------------------
    # ACADEMIC ENROLLMENT AND ACCOMMODATION INDEPENDENCE
    # ---------------------------------------------------------

    def prepare_student_academic_context(self):
        """
        Register academic records for the student who already
        has an accommodation reservation.
        """
        today = timezone.localdate()
        academic_year = AcademicYear.objects.create(
            name="2026/2027",
            start_date=today - timedelta(days=400),
            end_date=today - timedelta(days=60),
            is_active=True,
            is_current=True,
        )

        program = Program.objects.create(
            code="LANG-ZH",
            name="Chinese Language",
            program_type=Program.ProgramType.LANGUAGE,
            instruction_language=Program.InstructionLanguage.CHINESE,
        )

        enrollment = EnrollmentService.create_enrollment(
            actor=self.admin,
            student=self.student,
            program=program,
            academic_year=academic_year,
            start_date=academic_year.start_date,
            is_primary=True,
        )

        placement = CampusAssignmentService.assign_student(
            actor=self.admin,
            student=self.student,
            campus=self.building.campus,
            academic_year=academic_year,
            start_date=academic_year.start_date,
        )

        return enrollment, placement

    def get_student_readiness_checks(self):
        """Read the actual student profile readiness presentation."""
        self.client.force_login(self.admin)

        response = self.client.get(
            reverse(
                "profiles:student-detail",
                args=[self.student.pk],
            ),
        )

        self.assertEqual(response.status_code, 200)

        return {
            check["key"]: check["passed"]
            for check in response.context[
                "profile_readiness"
            ]["checks"]
        }

    def get_student_accommodation_snapshot(self):
        """
        Capture accommodation records before an academic operation.

        Comparing the complete persisted records also detects accidental
        changes to review flags, timestamps and assignment metadata.
        """
        return list(
            Assignment.objects.filter(
                student=self.student,
            )
            .order_by("pk")
            .values()
        )

    def test_academic_lifecycle_does_not_modify_accommodation(self):
        enrollment, placement = (
            self.prepare_student_academic_context()
        )

        original_assignments = (
            self.get_student_accommodation_snapshot()
        )

        original_admission = self.student.admission_status
        original_eligibility = self.student.eligibility_status
        original_booking_eligibility = self.student.can_book()

        original_account_status = self.student.user.accountStatus
        original_account_active = self.student.user.is_active

        original_placement_version = placement.updated_at

        original_readiness = (
            self.get_student_readiness_checks()
        )

        self.assertNotIn("enrollment", original_readiness)

        self.assertTrue(
            original_readiness["campus"],
        )

        # Suspension removes the current enrollment while preserving housing readiness.
        EnrollmentService.suspend_enrollment(
            actor=self.admin,
            enrollment=enrollment,
        )

        enrollment.refresh_from_db()

        self.assertIsNone(
            self.student.current_enrollment,
        )

        suspended_readiness = (
            self.get_student_readiness_checks()
        )


        self.assertEqual(
            suspended_readiness,
            original_readiness,
        )

        self.assertEqual(
            self.get_student_accommodation_snapshot(),
            original_assignments,
        )

        # Resumption does not automatically restore the primary
        # designation.
        EnrollmentService.activate_enrollment(
            actor=self.admin,
            enrollment=enrollment,
        )

        enrollment.refresh_from_db()

        self.assertFalse(enrollment.is_primary)

        self.assertIsNone(
            self.student.current_enrollment,
        )

        self.assertEqual(
            self.get_student_readiness_checks(),
            original_readiness,
        )

        # An explicit primary designation restores the student's
        # current academic enrollment.
        EnrollmentService.set_primary_enrollment(
            actor=self.admin,
            enrollment=enrollment,
        )

        self.assertEqual(
            self.student.current_enrollment,
            enrollment,
        )

        self.assertEqual(
            self.get_student_readiness_checks(),
            original_readiness,
        )

        # Academic completion removes the current enrollment,
        # without changing admission or accommodation decisions.
        EnrollmentService.complete_enrollment(
            actor=self.admin,
            enrollment=enrollment,
            end_date=date(2027, 6, 30),
        )

        enrollment.refresh_from_db()
        placement.refresh_from_db()
        self.student.refresh_from_db()
        self.student.user.refresh_from_db()

        self.assertEqual(
            enrollment.enrollment_status,
            StudentEnrollment.EnrollmentStatus.COMPLETED,
        )

        self.assertIsNone(
            self.student.current_enrollment,
        )

        self.assertEqual(
            self.get_student_readiness_checks(),
            original_readiness,
        )

        self.assertEqual(
            self.student.admission_status,
            original_admission,
        )

        self.assertEqual(
            self.student.eligibility_status,
            original_eligibility,
        )

        self.assertEqual(
            self.student.can_book(),
            original_booking_eligibility,
        )

        self.assertEqual(
            self.student.user.accountStatus,
            original_account_status,
        )

        self.assertEqual(
            self.student.user.is_active,
            original_account_active,
        )

        self.assertEqual(
            self.student.current_campus_assignment,
            placement,
        )

        self.assertEqual(
            placement.updated_at,
            original_placement_version,
        )

        self.assertEqual(
            self.get_student_accommodation_snapshot(),
            original_assignments,
        )

    def test_academic_withdrawal_is_not_university_withdrawal(self):
        """
        Withdrawing from one academic enrollment must not be confused
        with withdrawing the student's institutional admission.
        """
        enrollment, placement = (
            self.prepare_student_academic_context()
        )

        original_assignments = (
            self.get_student_accommodation_snapshot()
        )

        EnrollmentService.withdraw_enrollment(
            actor=self.admin,
            enrollment=enrollment,
            end_date=date(2027, 1, 1),
        )

        enrollment.refresh_from_db()
        self.student.refresh_from_db()
        self.reservation.refresh_from_db()
        placement.refresh_from_db()

        self.assertEqual(
            enrollment.enrollment_status,
            StudentEnrollment.EnrollmentStatus.WITHDRAWN,
        )

        self.assertEqual(
            self.student.admission_status,
            Student.AdmissionStatus.ACCEPTED,
        )

        self.assertEqual(
            self.student.eligibility_status,
            Student.EligibilityStatus.ELIGIBLE,
        )

        self.assertIsNone(
            self.student.current_enrollment,
        )

        self.assertEqual(
            self.student.current_campus_assignment,
            placement,
        )

        self.assertEqual(
            self.reservation.status,
            Assignment.Status.RESERVED,
        )

        self.assertEqual(
            self.get_student_accommodation_snapshot(),
            original_assignments,
        )
        
    def assert_reservation_blocks_campus_change(self, operation, **values):
        existing = self.get_student_accommodation_snapshot()
        campus = self.student.current_campus_assignment
        with self.assertRaisesMessage(ConflictError, "Resolve the open housing records"):
            operation(**values)
        self.assertEqual(self.get_student_accommodation_snapshot(), existing)
        self.assertEqual(self.student.current_campus_assignment, campus)
        AssignmentService.cancel_reservation(
            actor=self.admin, assignment=self.reservation, reason="Explicit resolution before campus decision",
        )

    def test_academic_campus_transfer_preserves_accommodation(self):
        """
        Academic campus transfer preserves housing records after explicit resolution.
        """
        enrollment, source = (
            self.prepare_student_academic_context()
        )

        destination_campus = Campus.objects.create(
            university=self.building.campus.university,
            code="DESTINATION",
            name="Destination Campus",
            address="Second University Road",
            city="Taiyuan",
            province="Shanxi",
            country="CN",
            timezone="Asia/Shanghai",
        )

        values = dict(
            actor=self.admin, student=self.student, new_campus=destination_campus,
            academic_year=source.academic_year, start_date=source.start_date + timedelta(days=30),
            reason="Academic campus relocation", expected_assignment_id=source.pk,
            expected_updated_at=source.updated_at,
        )
        self.assert_reservation_blocks_campus_change(CampusAssignmentService.transfer_student, **values)

        original_assignments = (
            self.get_student_accommodation_snapshot()
        )

        original_enrollment_version = enrollment.updated_at
        original_admission = self.student.admission_status
        original_eligibility = self.student.eligibility_status

        original_bed_id = self.reservation.bed_id

        original_bed_state = (
            Bed.objects
            .filter(pk=original_bed_id)
            .values()
            .get()
        )

        destination = CampusAssignmentService.transfer_student(**values)

        source.refresh_from_db()
        self.student.refresh_from_db()
        self.reservation.refresh_from_db()
        enrollment.refresh_from_db()

        # Academic location must now reference the new campus.
        self.assertEqual(
            self.student.current_campus_assignment,
            destination,
        )

        self.assertEqual(
            destination.campus,
            destination_campus,
        )

        self.assertEqual(
            source.status,
            source.AssignmentStatus.TRANSFERRED,
        )

        self.assertEqual(
            source.end_date,
            destination.start_date,
        )

        # The academic enrollment remains independent.
        self.assertEqual(
            enrollment.updated_at,
            original_enrollment_version,
        )

        self.assertEqual(
            self.student.current_enrollment,
            enrollment,
        )

        self.assertEqual(
            self.student.admission_status,
            original_admission,
        )

        self.assertEqual(
            self.student.eligibility_status,
            original_eligibility,
        )

        # The cancelled housing record and its original bed remain intact.
        self.assertEqual(
            self.reservation.status,
            Assignment.Status.CANCELLED,
        )

        self.assertEqual(
            self.reservation.bed_id,
            original_bed_id,
        )

        self.assertEqual(
            self.get_student_accommodation_snapshot(),
            original_assignments,
        )

        self.assertEqual(
            Bed.objects
            .filter(pk=original_bed_id)
            .values()
            .get(),
            original_bed_state,
        )

        # The profile should continue to identify a valid current
        # campus placement after the transfer.
        readiness = self.get_student_readiness_checks()

        self.assertTrue(readiness["campus"])
        self.assertNotIn("enrollment", readiness)

    def test_ending_academic_campus_placement_preserves_accommodation(
        self,
    ):
        """
        Ending a campus placement requires a separate reservation decision.
        """
        enrollment, placement = (
            self.prepare_student_academic_context()
        )

        values = dict(
            actor=self.admin, assignment=placement, end_date=placement.start_date + timedelta(days=30),
            expected_updated_at=placement.updated_at,
        )
        self.assert_reservation_blocks_campus_change(CampusAssignmentService.end_assignment, **values)

        original_assignments = (
            self.get_student_accommodation_snapshot()
        )

        original_enrollment_version = enrollment.updated_at

        original_admission = self.student.admission_status
        original_eligibility = self.student.eligibility_status
        original_booking_eligibility = self.student.can_book()

        original_account_status = (
            self.student.user.accountStatus
        )

        original_account_active = self.student.user.is_active

        original_bed_state = (
            Bed.objects
            .filter(pk=self.reservation.bed_id)
            .values()
            .get()
        )

        original_readiness = (
            self.get_student_readiness_checks()
        )

        self.assertTrue(original_readiness["campus"])
        self.assertNotIn("enrollment", original_readiness)

        CampusAssignmentService.end_assignment(**values)

        placement.refresh_from_db()
        enrollment.refresh_from_db()
        self.student.refresh_from_db()
        self.student.user.refresh_from_db()
        self.reservation.refresh_from_db()

        self.assertEqual(
            placement.status,
            placement.AssignmentStatus.ENDED,
        )

        self.assertIsNone(
            self.student.current_campus_assignment,
        )

        # Academic enrollment and institutional standing remain intact.
        self.assertEqual(
            self.student.current_enrollment,
            enrollment,
        )

        self.assertEqual(
            enrollment.updated_at,
            original_enrollment_version,
        )

        self.assertEqual(
            self.student.admission_status,
            original_admission,
        )

        self.assertEqual(
            self.student.eligibility_status,
            original_eligibility,
        )

        self.assertEqual(
            self.student.can_book(),
            original_booking_eligibility,
        )

        self.assertEqual(
            self.student.user.accountStatus,
            original_account_status,
        )

        self.assertEqual(
            self.student.user.is_active,
            original_account_active,
        )

        # The campus decision preserves the previously cancelled housing record.
        self.assertEqual(
            self.reservation.status,
            Assignment.Status.CANCELLED,
        )

        self.assertEqual(
            self.get_student_accommodation_snapshot(),
            original_assignments,
        )

        self.assertEqual(
            Bed.objects
            .filter(pk=self.reservation.bed_id)
            .values()
            .get(),
            original_bed_state,
        )

        # Only the campus readiness check should change.
        expected_readiness = original_readiness.copy()
        expected_readiness["campus"] = False

        self.assertEqual(
            self.get_student_readiness_checks(),
            expected_readiness,
        )
        
    def test_bulk_eligibility_update_preserves_reservation(self):
        """Bulk eligibility changes must trigger ordinary housing review."""
        original_bed_id = self.reservation.bed_id

        plan = plan_profile_update(
            actor=self.admin,
            kind="students",
            row=ImportRow(
                2,
                {
                    "student_id": self.student.student_id,
                    "eligibility_status": "INELIGIBLE",
                },
            ),
        )

        apply_profile_update(
            actor=self.admin,
            plan=plan,
        )

        self.student.refresh_from_db()
        self.reservation.refresh_from_db()
        self.historical_assignment.refresh_from_db()

        self.assertEqual(
            self.student.eligibility_status,
            Student.EligibilityStatus.INELIGIBLE,
        )

        self.assertEqual(
            self.reservation.review_status,
            Assignment.ReviewStatus.PENDING,
        )

        self.assertEqual(
            self.reservation.status,
            Assignment.Status.RESERVED,
        )

        self.assertEqual(
            self.reservation.bed_id,
            original_bed_id,
        )

        self.assertEqual(
            self.historical_assignment.status,
            Assignment.Status.CHECKED_OUT,
        )

        self.assertEqual(
            self.historical_assignment.review_status,
            Assignment.ReviewStatus.NOT_REQUIRED,
        )

    def test_bulk_nationality_update_triggers_population_review(self):
        """Nationality correction must preserve existing accommodation."""
        original_bed_id = self.reservation.bed_id

        plan = plan_profile_update(
            actor=self.admin,
            kind="students",
            row=ImportRow(
                2,
                {
                    "student_id": self.student.student_id,
                    "nationality": "CN",
                },
            ),
        )

        apply_profile_update(
            actor=self.admin,
            plan=plan,
        )

        self.student.refresh_from_db()
        self.reservation.refresh_from_db()
        self.occupied_assignment.refresh_from_db()

        self.assertEqual(
            self.student.nationality.code,
            "CN",
        )

        self.assertEqual(
            self.reservation.review_status,
            Assignment.ReviewStatus.PENDING,
        )

        self.assertEqual(
            self.reservation.status,
            Assignment.Status.RESERVED,
        )

        self.assertEqual(
            self.reservation.bed_id,
            original_bed_id,
        )

        self.assertEqual(
            self.occupied_assignment.review_status,
            Assignment.ReviewStatus.NOT_REQUIRED,
        )

    def test_bulk_academic_progression_preserves_accommodation(self):
        """
        Record progression on the original enrollment and preserve housing records.
        """
        enrollment, placement = (
            self.prepare_student_academic_context()
        )

        effective_date = timezone.localdate()
        next_year = AcademicYear.objects.create(
            name="2027/2028",
            start_date=effective_date - timedelta(days=1),
            end_date=effective_date + timedelta(days=364),
            is_active=True,
            is_current=False,
        )

        assignment_snapshot = (
            self.get_student_accommodation_snapshot()
        )

        previous_placement = (
            StudentAssignCampus.objects.values().get(
                pk=placement.pk,
            )
        )

        plan = plan_academic_update(
            actor=self.admin,
            row=ImportRow(
                2,
                {
                    "student_id": self.student.student_id,
                    "academic_year": next_year.name,
                    "program_code": enrollment.program.code,
                    "enrollment_start_date": effective_date.isoformat(),
                    "campus_id": placement.campus_id,
                    "campus_start_date": effective_date.isoformat(),
                },
            ),
        )

        apply_academic_update(
            actor=self.admin,
            plan=plan,
        )

        self.assertEqual(plan.enrollment_action, "PROGRESS")
        self.assertEqual(plan.campus_action, "SKIP")
        self.assertEqual(list(self.student.enrollments.all()), [enrollment])
        self.assertEqual(list(self.student.campus_assignments.all()), [placement])
        original_intake, original_start = enrollment.academic_year_id, enrollment.start_date
        enrollment.refresh_from_db()
        self.assertEqual(enrollment.academic_year_id, original_intake)
        self.assertEqual(enrollment.start_date, original_start)
        self.assertTrue(enrollment.is_primary)
        progression = enrollment.progressions.get()
        self.assertEqual(progression.academic_year, next_year)
        self.assertEqual(progression.effective_date, effective_date)

        self.assertEqual(
            StudentAssignCampus.objects.values().get(
                pk=placement.pk,
            ),
            previous_placement,
        )

        self.assertEqual(
            self.get_student_accommodation_snapshot(),
            assignment_snapshot,
        )
