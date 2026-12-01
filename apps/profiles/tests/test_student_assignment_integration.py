
"""Integration tests between student lifecycle and accommodation assignments."""

from datetime import date, timedelta

from django.db import transaction
from django.test import TestCase
from django.utils import timezone

from apps.accounts.models import User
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
from apps.core.models.gender_model import Gender
from apps.profiles.student.models.student_models import Student
from apps.profiles.student.services.student_service import StudentService
from apps.university.models import University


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
