from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from threading import Barrier
from zoneinfo import ZoneInfo

from django.db import connection, connections
from django.test import TestCase, TransactionTestCase
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import User
from apps.accommodations.models import Bed, Building, Campus
from apps.accommodations.services.room_service import RoomService
from apps.accommodations.tests import make_hierarchy
from apps.assignments.models import AllocationRequest, AllocationRequestMember, Assignment
from apps.assignments.services.allocation_service import AllocationService
from apps.assignments.services.assignment_service import AssignmentService
from apps.bookings.models.booking_models import BookingHold, BookingParticipant, BookingPeriod, BookingRequest
from apps.bookings.services.booking_service import BookingService
from apps.core.exceptions import ConflictError
from apps.core.models.gender_model import Gender
from apps.profiles.staff.models.staff_models import Staff
from apps.profiles.student.models.academic_year import AcademicYear
from apps.profiles.student.models.campus_assignment import StudentAssignCampus
from apps.profiles.student.models.student_models import Student


def allocation_url(name, *args):
    return reverse(f"assignments:{name}", args=args)


def make_year(building):
    day = timezone.localdate(timezone=ZoneInfo(building.campus.timezone))
    return AcademicYear.objects.create(
        name="Test term", start_date=day - timedelta(days=7), end_date=day + timedelta(days=30),
    )


def make_student(identifier, campus, year, *, start_date=None):
    gender, _ = Gender.objects.get_or_create(code="M", defaults={"name": "Male"})
    user = User.objects.create_student(date_of_birth=date(2003, 1, 1))
    user.is_claimed = True
    user.save(update_fields=["is_claimed"])
    student = Student.objects.create(
        user=user, student_id=identifier, first_name="Fictional", last_name=identifier,
        nationality="LR", gender=gender, admission_status=Student.AdmissionStatus.ACCEPTED,
        eligibility_status=Student.EligibilityStatus.ELIGIBLE,
    )
    StudentAssignCampus.objects.create(
        student=student, campus=campus, academic_year=year, start_date=start_date or year.start_date,
    )
    return student


def make_staff(identifier, building, role, *, status=Staff.Status.ACTIVE):
    user = User.objects.create_staff(date_of_birth=date(1990, 1, 1))
    user.is_claimed = True
    user.save(update_fields=["is_claimed"])
    gender, _ = Gender.objects.get_or_create(code="M", defaults={"name": "Male"})
    Staff.objects.create(
        user=user, staff_id=identifier, first_name="Fictional", last_name=identifier,
        gender=gender, building=building, role=role, status=status,
    )
    return user


class AllocationWorkflowTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.admin = User.objects.create_superuser(email="allocation-admin@example.test", password="OnlyTestFixtures!")
        cls.floor = make_hierarchy()
        cls.building = cls.floor.building
        cls.campus = cls.building.campus
        cls.room = RoomService.create_room(actor=cls.admin, floor=cls.floor)
        cls.beds = list(cls.room.beds.order_by("position"))
        cls.year = make_year(cls.building)
        cls.day = cls.year.start_date + timedelta(days=9)
        cls.first = make_student("TEST101", cls.campus, cls.year, start_date=cls.day)
        cls.second = make_student("TEST102", cls.campus, cls.year)
        other_campus = Campus.objects.create(
            university=cls.campus.university, name="Other campus", code="OTHER",
            country="LR", timezone="Africa/Monrovia",
        )
        cls.outsider = make_student("FOREIGN", other_campus, cls.year)
        cls.staff = make_staff("ALLOCWORK", cls.building, Staff.Role.BUILDING_STAFF)
        cls.manager = make_staff("ALLOCMGR", cls.building, Staff.Role.BUILDING_MANAGER)

    def schedule(self, **extra):
        return {
            "building_id": self.building.pk, "expected_check_in": self.day,
            "check_in_deadline": self.day + timedelta(days=1), "grace_period_days": 2,
            "notes": "Internal allocation note", **extra,
        }

    def configure(self, strategy, actor=None):
        self.client.force_login(actor or self.admin)
        values = {
            "building_number": self.building.building_number, "name": self.building.name,
            "code": self.building.code, "student_population": self.building.student_population,
            "gender_policy": self.building.gender_policy, "max_floors": self.building.max_floors,
            "default_bed_configuration": self.building.default_bed_configuration_id,
        }
        if strategy is not None:
            values["allocation_strategy"] = strategy
        return self.client.post(reverse("accommodation:building-update", args=[self.building.pk]), values)

    def approve(self, route, request, *, actor=None):
        self.client.force_login(actor or self.manager)
        url = allocation_url(route, request.pk)
        page = self.client.get(url)
        self.assertContains(page, 'name="snapshot"')
        token = page.context["form"]["snapshot"].value()
        self.assertRedirects(
            self.client.post(url, {"snapshot": token}),
            allocation_url("allocation-request-detail", request.pk),
        )
        return token

    def test_automatic_individual_and_student_scope(self):
        self.assertEqual(self.configure("AUTOMATIC").status_code, 302)
        self.client.force_login(self.staff)
        url = allocation_url("automatic-allocation")
        page = self.client.get(url, {"building_id": self.building.pk, "expected_check_in": self.day})
        self.assertContains(page, self.first.student_id)
        self.assertNotContains(page, self.outsider.student_id)
        forged = self.client.post(url, self.schedule(student_id=self.outsider.pk))
        self.assertIn("student_id", forged.context["form"].errors)
        response = self.client.post(url, self.schedule(student_id=self.first.pk))
        assignment = Assignment.objects.get(student=self.first)
        self.assertRedirects(response, allocation_url("assignment-detail", assignment.pk))
        self.assertEqual(assignment.status, Assignment.Status.RESERVED)
        self.assertEqual(assignment.allocation_member.allocation_request.allocation_strategy, "AUTOMATIC")
        self.assertContains(self.client.get(allocation_url("assignment-list")), self.first.student_id)
        self.client.force_login(self.first.user)
        detail = self.client.get(response.url)
        self.assertContains(detail, "Last check-in day")
        self.assertNotContains(detail, "Internal allocation note")
        self.assertNotContains(detail, "Student profile")
        self.assertContains(self.client.get(allocation_url("assignment-list") + "?scope=all"), "My accommodation")
        self.assertEqual(self.client.get(allocation_url("allocation-request-list")).status_code, 403)
        self.client.force_login(self.outsider.user)
        self.assertEqual(self.client.get(response.url).status_code, 404)
        AssignmentService.cancel_reservation(actor=self.admin, assignment=assignment, reason="Internal reason")
        self.client.force_login(self.first.user)
        self.assertNotContains(self.client.get(allocation_url("assignment-list")), "View assignment")
        self.assertContains(self.client.get(allocation_url("assignment-list") + "?scope=all"), "Cancelled")
        self.assertNotContains(self.client.get(response.url), "Internal reason")

    def test_automatic_group_requires_partial_consent_and_can_withdraw_remainder(self):
        self.assertEqual(self.configure("AUTOMATIC").status_code, 302)
        self.beds[1].status = Bed.Status.MAINTENANCE
        self.beds[1].save(update_fields=["status"])
        self.client.force_login(self.staff)
        url = allocation_url("automatic-group-allocation")
        group = self.schedule(students=[self.first.pk, self.second.pk])
        self.assertTrue(self.client.post(url, group).context["form"].non_field_errors())
        self.assertFalse(AllocationRequest.objects.exists())

        response = self.client.post(url, {**group, "allow_partial": "on"})
        request = AllocationRequest.objects.get()
        self.assertRedirects(response, allocation_url("allocation-request-detail", request.pk))
        self.assertEqual(request.status, AllocationRequest.Status.PARTIALLY_ALLOCATED)
        queue = self.client.get(allocation_url("allocation-request-list"))
        self.assertContains(queue, "1 allocated")
        pending = request.members.unresolved().get()
        allocated = request.members.get(status=AllocationRequestMember.Status.ALLOCATED)
        self.assertEqual(self.client.post(
            allocation_url("allocation-member-withdraw", request.pk, allocated.pk), {"reason": "Attempt"},
        ).status_code, 404)
        self.assertRedirects(self.client.post(
            allocation_url("allocation-member-withdraw", request.pk, pending.pk), {"reason": "Withdrew"},
        ), response.url)
        pending.refresh_from_db()
        self.assertEqual(pending.status, AllocationRequestMember.Status.WITHDRAWN)
        self.assertEqual(Assignment.objects.count(), 1)

    def test_recommended_refresh_and_approval_survive_building_strategy_change(self):
        self.client.force_login(self.staff)
        response = self.client.post(
            allocation_url("recommended-allocation-prepare"), self.schedule(students=[self.first.pk]),
        )
        request = AllocationRequest.objects.get()
        self.assertRedirects(response, allocation_url("allocation-request-detail", request.pk))
        self.assertFalse(Assignment.objects.exists())
        self.assertEqual(self.client.get(allocation_url("recommended-allocation-confirm", request.pk)).status_code, 403)
        self.assertRedirects(self.client.post(allocation_url("recommended-allocation-refresh", request.pk)), response.url)
        self.assertEqual(self.configure("MANUAL", self.manager).status_code, 302)
        self.assertEqual(self.configure(None, self.manager).status_code, 302)
        self.building.refresh_from_db()
        self.assertEqual(self.building.allocation_strategy, "MANUAL")

        self.client.force_login(self.manager)
        confirm = allocation_url("recommended-allocation-confirm", request.pk)
        forged = self.client.post(confirm, {"snapshot": "tampered"})
        self.assertContains(forged, "approval form is invalid")
        self.assertFalse(Assignment.objects.exists())
        snapshot = self.approve("recommended-allocation-confirm", request)
        self.assertEqual(Assignment.objects.count(), 1)
        self.client.post(confirm, {"snapshot": snapshot})
        self.assertEqual(Assignment.objects.count(), 1)
        request.refresh_from_db()
        self.assertEqual(request.allocation_strategy, "RECOMMENDED")
        self.assertEqual(request.status, AllocationRequest.Status.COMPLETED)

    def test_manual_group_revision_requires_fresh_review(self):
        self.assertEqual(self.configure("MANUAL").status_code, 302)
        self.client.force_login(self.staff)
        prepare = allocation_url("manual-allocation-prepare")
        self.assertContains(self.client.get(prepare), "selections-0-student")
        payload = self.schedule(**{
            "selections-TOTAL_FORMS": 2, "selections-INITIAL_FORMS": 0,
            "selections-0-student": self.first.pk, "selections-0-bed": self.beds[0].pk,
            "selections-1-student": self.second.pk, "selections-1-bed": self.beds[1].pk,
        })
        duplicate = self.client.post(prepare, {**payload, "selections-1-bed": self.beds[0].pk})
        self.assertIn(
            "This bed has already been selected.",
            duplicate.context["selection_formset"].forms[1].errors["bed"],
        )
        self.assertFalse(AllocationRequest.objects.exists())
        self.assertEqual(self.client.post(prepare, payload).status_code, 302)
        request = AllocationRequest.objects.get()
        self.assertEqual(request.members.count(), 2)
        self.assertFalse(Assignment.objects.exists())
        approve_url = allocation_url("manual-allocation-approve", request.pk)
        self.client.force_login(self.manager)
        old = self.client.get(approve_url).context["form"]["snapshot"].value()

        self.client.force_login(self.staff)
        members = {member.student_id: member for member in request.members.all()}
        revise = allocation_url("manual-allocation-revise", request.pk)
        self.assertContains(self.client.get(revise), self.first.student_id)
        self.assertEqual(self.client.post(revise, {
            f"bed_{members[self.first.pk].pk}": self.beds[1].pk,
            f"bed_{members[self.second.pk].pk}": self.beds[0].pk,
        }).status_code, 302)
        self.client.force_login(self.manager)
        self.assertContains(self.client.post(approve_url, {"snapshot": old}), "selected beds changed")
        self.approve("manual-allocation-approve", request)
        self.assertEqual(Assignment.objects.get(student=self.first).bed, self.beds[1])
        self.assertEqual(Assignment.objects.get(student=self.second).bed, self.beds[0])

    def test_manual_single_can_be_cancelled_rejected_or_approved(self):
        self.assertEqual(self.configure("MANUAL").status_code, 302)
        prepare = allocation_url("manual-allocation-prepare")
        payload = self.schedule(**{
            "selections-TOTAL_FORMS": 1, "selections-INITIAL_FORMS": 0,
            "selections-0-student": self.first.pk, "selections-0-bed": self.beds[0].pk,
        })
        self.client.force_login(self.staff)
        self.assertTrue(self.client.post(prepare, {**payload, "allow_partial": "on"}).context["form"].errors)
        self.assertEqual(self.client.post(prepare, payload).status_code, 302)
        first = AllocationRequest.objects.get()
        self.assertEqual(self.client.post(allocation_url("allocation-request-reject", first.pk)).status_code, 403)
        self.assertEqual(self.client.post(allocation_url("allocation-request-cancel", first.pk), {
            "reason": "Requester cancelled",
        }).status_code, 302)
        first.refresh_from_db()
        self.assertEqual(first.status, AllocationRequest.Status.CANCELLED)

        self.assertEqual(self.client.post(prepare, payload).status_code, 302)
        second = AllocationRequest.objects.exclude(pk=first.pk).get()
        self.client.force_login(self.manager)
        self.assertEqual(self.client.post(allocation_url("allocation-request-reject", second.pk), {
            "reason": "Manager rejected",
        }).status_code, 302)
        second.refresh_from_db()
        self.assertEqual(second.status, AllocationRequest.Status.REJECTED)
        self.assertFalse(Assignment.objects.exists())

        self.client.force_login(self.staff)
        self.assertEqual(self.client.post(prepare, payload).status_code, 302)
        third = AllocationRequest.objects.exclude(pk__in=[first.pk, second.pk]).get()
        self.approve("manual-allocation-approve", third)
        self.assertEqual(third.members.get().assignment.bed, self.beds[0])

    def test_booking_requests_are_read_only_and_open_holds_block_manual_choices(self):
        self.assertEqual(self.configure("MANUAL").status_code, 302)
        now = timezone.now()
        period = BookingPeriod.objects.create(
            building=self.building, name="Test period",
            opens_at=now - timedelta(days=1), closes_at=now + timedelta(days=2),
        )
        booking = BookingRequest.objects.create(
            applicant=self.second, room=self.room, period=period,
            planned_check_in=self.day, expires_at=now + timedelta(hours=1),
        )
        participant = BookingParticipant.objects.create(booking=booking, student=self.second)
        BookingHold.objects.create(participant=participant, bed=self.beds[0])
        BookingService.approve_solo(
            actor=self.manager, booking_id=booking.pk, check_in_deadline=self.day,
        )
        allocation = AllocationRequest.objects.get(booking_request=booking)
        self.assertEqual(allocation.allocation_strategy, "MANUAL")
        self.client.force_login(self.manager)
        page = self.client.get(allocation_url("allocation-request-detail", allocation.pk))
        self.assertContains(page, "managed through the booking workflow")
        for route in ("manual-allocation-revise", "manual-allocation-approve", "allocation-request-cancel"):
            url = allocation_url(route, allocation.pk)
            self.assertEqual(self.client.get(url).status_code, 404)
            self.assertEqual(self.client.post(url).status_code, 404)
        response = self.client.post(allocation_url("manual-allocation-prepare"), self.schedule(**{
            "selections-TOTAL_FORMS": 1, "selections-INITIAL_FORMS": 0,
            "selections-0-student": self.first.pk, "selections-0-bed": self.beds[0].pk,
        }))
        self.assertIn("bed", response.context["selection_formset"].forms[0].errors)
        self.assertFalse(Assignment.objects.exists())
        self.assertEqual(self.configure("AUTOMATIC").status_code, 302)
        BookingService.prepare_solo_allocation(actor=self.staff, booking_id=booking.pk, selected_bed_id=self.beds[0].pk)
        BookingService.confirm_solo_allocation(actor=self.manager, booking_id=booking.pk, expected_bed_id=self.beds[0].pk)
        self.assertEqual(Assignment.objects.get().bed, self.beds[0])
        allocation.refresh_from_db()
        self.assertEqual(allocation.allocation_strategy, "MANUAL")

    def test_only_active_building_staff_can_open_operations(self):
        queue = allocation_url("allocation-request-list")
        assignments = allocation_url("assignment-list")
        self.assertEqual(self.client.get(queue).status_code, 302)
        self.assertEqual(self.client.get(assignments).status_code, 302)
        unassigned = User.objects.create_staff(date_of_birth=date(1990, 1, 1))
        unassigned.is_claimed = True
        unassigned.save(update_fields=["is_claimed"])
        self.client.force_login(unassigned)
        self.assertEqual(self.client.get(queue).status_code, 403)
        self.assertEqual(self.client.get(assignments).status_code, 403)
        inactive = make_staff("INACTIVE", self.building, Staff.Role.BUILDING_STAFF, status=Staff.Status.INACTIVE)
        self.client.force_login(inactive)
        self.assertEqual(self.client.get(queue).status_code, 403)
        self.assertEqual(self.client.get(assignments).status_code, 403)
        self.client.force_login(self.staff)
        self.assertEqual(self.configure("MANUAL", self.staff).status_code, 403)

    def test_invalid_schedules_and_ineligible_candidates_leave_no_requests(self):
        self.assertEqual(self.configure("AUTOMATIC").status_code, 302)
        self.client.force_login(self.staff)
        url = allocation_url("automatic-allocation")
        today = self.day - timedelta(days=2)
        too_early = self.client.post(url, self.schedule(student_id=self.first.pk, expected_check_in=today))
        self.assertIn("student_id", too_early.context["form"].errors)
        invalid_deadline = self.client.post(url, self.schedule(student_id=self.first.pk, check_in_deadline=today))
        self.assertTrue(invalid_deadline.context["form"].non_field_errors())

        self.floor.is_restricted = True
        self.floor.save(update_fields=["is_restricted"])
        unavailable = self.client.post(url, self.schedule(student_id=self.first.pk))
        self.assertTrue(unavailable.context["form"].non_field_errors())
        self.first.eligibility_status = Student.EligibilityStatus.INELIGIBLE
        self.first.save(update_fields=["eligibility_status"])
        ineligible = self.client.post(url, self.schedule(student_id=self.first.pk))
        self.assertIn("ineligible", str(ineligible.context["form"].non_field_errors()))
        self.assertFalse(AllocationRequest.objects.exists())
        self.assertFalse(Assignment.objects.exists())


class AllocationContentionTests(TransactionTestCase):
    def test_competing_automatic_allocations_cannot_reserve_the_same_bed(self):
        self.assertEqual(connection.vendor, "postgresql")
        actor = User.objects.create_superuser(email="allocator-concurrency@example.test", password="OnlyTestFixtures!")
        floor = make_hierarchy()
        building = floor.building
        building.allocation_strategy = Building.AllocationStrategy.AUTOMATIC
        building.save(update_fields=["allocation_strategy"])
        room = RoomService.create_room(actor=actor, floor=floor)
        room.beds.filter(position=2).update(status=Bed.Status.MAINTENANCE)
        year = make_year(building)
        students = [make_student(code, building.campus, year) for code in ("RACE101", "RACE102")]
        day = year.start_date + timedelta(days=9)
        start = Barrier(2, timeout=5)

        def reserve(student):
            try:
                with connections["default"].cursor() as cursor:
                    cursor.execute("SET lock_timeout = '5s'")
                    cursor.execute("SET statement_timeout = '10s'")
                start.wait()
                return AllocationService.execute_automatic_allocation(
                    actor=actor, student=student, building=building,
                    expected_check_in=day, check_in_deadline=day,
                ).bed_id
            except ConflictError:
                return "conflict"
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=2) as pool:
            attempts = [pool.submit(reserve, student) for student in students]
            results = [attempt.result(timeout=20) for attempt in attempts]
        self.assertCountEqual(results, [room.beds.get(position=1).pk, "conflict"])
        self.assertEqual(Assignment.objects.count(), 1)
        self.assertEqual(AllocationRequest.objects.count(), 1)
        self.assertEqual(AllocationRequestMember.objects.count(), 1)
