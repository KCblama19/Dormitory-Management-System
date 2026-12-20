from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, time, timedelta
from io import StringIO
from threading import Barrier, local
from unittest.mock import patch
from zoneinfo import ZoneInfo

from django.core.management import call_command
from django.db import IntegrityError, OperationalError, connection, connections, transaction
from django.db.migrations.executor import MigrationExecutor
from django.test import Client, TestCase, TransactionTestCase
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import User
from apps.accommodations.models import Bed, Building, Campus, Floor
from apps.accommodations.services.room_service import RoomService
from apps.accommodations.tests import make_hierarchy
from apps.assignments.models import AllocationRequest, AllocationRequestMember, Assignment, TransferRequest
from apps.assignments.services.allocation_service import AllocationService
from apps.assignments.services.assignment_service import AssignmentService
from apps.assignments.services.transfer_service import TransferService
from apps.assignments.views.allocation_authorization import establish_allocation_authorization
from apps.bookings.models.booking_models import BookingHold, BookingParticipant, BookingPeriod, BookingRequest
from apps.bookings.services.booking_service import BookingService
from apps.core.models.audit import AuditRecord
from apps.core.exceptions import ConflictError, PermissionDenied, ValidationError
from apps.core.models.gender_model import Gender
from apps.profiles.staff.models.staff_models import Staff
from apps.profiles.student.models.academic_year import AcademicYear
from apps.profiles.student.models.campus_assignment import StudentAssignCampus
from apps.profiles.student.models.student_models import Student
from apps.profiles.student.services.campus_assignment_service import CampusAssignmentService
from apps.profiles.student.services.building_placement_service import BuildingPlacementService
from apps.profiles.student.services.student_service import StudentService


def allocation_url(name, *args):
    return reverse(f"assignments:{name}", args=args)


def make_year(building):
    day = timezone.localdate(timezone=ZoneInfo(building.campus.timezone))
    return AcademicYear.objects.create(
        name="Test term", start_date=day - timedelta(days=7), end_date=day + timedelta(days=30),
    )


def make_student(identifier, campus, year, *, start_date=None, building=None, actor=None):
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
    if building is not None:
        from apps.profiles.student.services.building_placement_service import BuildingPlacementService
        BuildingPlacementService.authorize(actor=actor, student=student, building=building,
                                          start_date=start_date or year.start_date, reason="Fixture housing placement")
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
        cls.first = make_student("TEST101", cls.campus, cls.year, start_date=cls.day, building=cls.building, actor=cls.admin)
        cls.second = make_student("TEST102", cls.campus, cls.year, building=cls.building, actor=cls.admin)
        other_campus = Campus.objects.create(
            university=cls.campus.university, name="Other campus", code="OTHER",
            country="LR", timezone="Africa/Monrovia",
        )
        cls.outsider = make_student("FOREIGN", other_campus, cls.year)
        cls.staff = make_staff("ALLOCWORK", cls.building, Staff.Role.BUILDING_STAFF)
        cls.manager = make_staff("ALLOCMGR", cls.building, Staff.Role.BUILDING_MANAGER)

    def schedule(self, **extra):
        return {
            "campus": self.campus.pk, "building_id": self.building.pk, "expected_check_in": self.day,
            "check_in_deadline": self.day + timedelta(days=1), "grace_period_days": 2,
            "notes": "Internal allocation note", **extra,
        }

    def test_contextual_authorization_keeps_valid_roster_and_invalidates_inventory(self):
        student = make_student("NEEDSPLACE", self.campus, self.year)
        student.campus_assignments.all().delete()
        self.client.force_login(self.admin)
        url = allocation_url("allocation-new")
        data = self.schedule(
            method="MANUAL", q=student.student_id, students=[self.first.pk, self.outsider.pk],
            selected_room=self.room.pk, saved_recommendation="old-recommendation",
            **{f"bed_{self.first.pk}": self.beds[0].pk},
        )
        search = self.client.post(url, {**data, "action": "find"})
        self.assertContains(search, "No campus placement covers the expected arrival.")
        self.assertContains(search, "effective placement exists at another campus")
        review = self.client.post(url, {**data, "review_authorization": student.pk})
        self.assertContains(review, "Review institutional authorization")
        self.assertContains(review, self.day.strftime("%d %b %Y").lstrip("0"))
        self.assertFalse(student.campus_assignments.exists())
        confirmation = {**data, "action": "confirm_authorization", "authorization_review": review.context["authorization_review"]}
        missing_reason = self.client.post(url, confirmation)
        self.assertContains(missing_reason, "This field is required.")
        result = self.client.post(url, {**confirmation, "authorization-reason": "Reviewed both institutional records"})
        placement = student.campus_assignments.get()
        self.assertEqual((placement.campus, placement.start_date), (self.campus, self.day))
        self.assertEqual(placement.building_placements.get().building, self.building)
        self.assertEqual(result.context["roster"], [(str(self.first.pk), self.first)])
        self.assertEqual(result.context["form"]["expected_check_in"].value(), self.day.isoformat())
        self.assertIn(student, result.context["candidate_page"])
        self.assertEqual(result.context["saved_beds"], {})
        self.assertFalse(result.context["saved_room"])
        self.assertFalse(result.context["selected_recommendation"])
        self.assertFalse(Assignment.objects.exists())
        self.assertFalse(AllocationRequest.objects.exists())

    def test_contextual_building_only_and_forged_or_stale_reviews(self):
        student = make_student("NEEDSBED", self.campus, self.year)
        campus = student.campus_assignments.get()
        url = allocation_url("allocation-new")
        data = self.schedule(method="AUTOMATIC", q=student.student_id)
        self.client.force_login(self.admin)
        self.assertContains(self.client.post(url, {**data, "action": "find"}), "No building designation covers")
        reviewed = self.client.post(url, {**data, "review_authorization": student.pk})
        confirm = {
            **data, "action": "confirm_authorization", "authorization-reason": "Verified authorization",
            "authorization_review": reviewed.context["authorization_review"],
        }
        for operator in (self.staff, self.manager):
            self.client.force_login(operator)
            search = self.client.post(url, {**data, "action": "find"})
            self.assertContains(search, "ask a global administrator")
            self.assertEqual(search.context["eligibility_issues"], [])
            self.assertFalse(list(search.context["candidate_page"]))
            self.assertEqual(self.client.post(url, confirm).status_code, 403)
            self.assertEqual(self.client.post(url, {**data, "review_authorization": student.pk}).status_code, 403)
        self.client.force_login(self.admin)
        self.assertContains(self.client.post(url, {**confirm, "authorization_review": "forged"}), "before confirming authorization")
        self.assertContains(self.client.post(url, {
            **confirm, "expected_check_in": self.day + timedelta(days=1),
        }), "destination or schedule changed")
        campus.save(update_fields=["updated_at"])
        self.assertContains(self.client.post(url, confirm), "authorization or housing status changed")
        self.assertFalse(campus.building_placements.exists())
        reviewed = self.client.post(url, {**data, "review_authorization": student.pk})
        result = self.client.post(url, {**confirm, "authorization_review": reviewed.context["authorization_review"]})
        self.assertContains(result, "Institutional authorization saved")
        self.assertEqual(campus.building_placements.get().reason, "Verified authorization")
        self.assertEqual(student.campus_assignments.count(), 1)

    def test_eligibility_explains_other_building_future_expired_and_commitments(self):
        other_building = Building.objects.create(
            campus=self.campus, name="Other Hall", code="OTHER", building_number="19", max_floors=2,
            default_bed_configuration=self.building.default_bed_configuration,
            gender_policy=self.building.gender_policy, student_population=self.building.student_population,
        )
        cross_building = make_student("OTHERBED", self.campus, self.year, building=other_building, actor=self.admin)
        future = make_student(
            "FUTUREBED", self.campus, self.year, start_date=self.day + timedelta(days=1),
        )
        future.campus_assignments.update(start_date=self.year.start_date)
        BuildingPlacementService.authorize(
            actor=self.admin, student=future, building=self.building,
            start_date=self.day + timedelta(days=1), reason="Scheduled fixture",
        )
        expired = make_student("EXPIREDBED", self.campus, self.year, building=self.building, actor=self.admin)
        BuildingPlacementService.end(
            actor=self.admin, student=expired, placement_id=expired.campus_assignments.get().building_placements.get().pk,
            end_date=self.day, reason="Ended fixture",
        )
        reservation = AllocationService.execute_automatic_allocation(
            actor=self.admin, student=self.second, building=self.building,
            expected_check_in=self.day, check_in_deadline=self.day,
        )
        self.client.force_login(self.admin)
        url = allocation_url("allocation-new")
        data = self.schedule(method="MANUAL", action="find", q=",".join(
            student.student_id for student in (cross_building, future, expired, self.first, self.second)
        ))
        result = self.client.post(url, data)
        self.assertContains(result, "designated to another building")
        self.assertContains(result, "designation starts after")
        self.assertContains(result, "designation has expired")
        self.assertContains(result, "has an active reservation")
        self.assertEqual(list(result.context["candidate_page"]), [self.first])
        self.assertContains(self.client.post(url, {
            **data, "review_authorization": future.pk,
        }), "authorization or housing status changed")
        AssignmentService.check_in(actor=self.admin, assignment=reservation, approve_early=True)
        self.client.force_login(self.manager)
        result = self.client.post(url, data)
        self.assertContains(result, "transfer or checkout workflow")
        self.assertEqual([issue.student for issue in result.context["eligibility_issues"]], [self.second])
        self.assertNotContains(result, 'name="review_authorization"')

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

    def recommendation(self, *, route="allocation-new", **extra):
        url = allocation_url(route)
        data = self.schedule(method="RECOMMENDED", students=[self.first.pk], **extra)
        preview = self.client.post(url, data)
        self.assertEqual(preview.status_code, 200)
        return url, data, preview.context["review"]["page"]

    def commit_workspace_review(self, url, data, *, action="confirm_reserve"):
        review = self.client.post(url, {**data, "action": "review_selection"})
        self.assertContains(review, "Last permitted check-in day")
        return self.client.post(url, {
            **data, "action": action, "exact_review": review.context["review"]["exact_snapshot"],
        })

    def commit_legacy_review(self, url, data):
        review = self.client.post(url, data)
        self.assertContains(review, "Last permitted check-in day")
        return self.client.post(url, {**data, "schedule_review": review.context["schedule_review"]})

    def test_workspace_uses_all_three_methods_in_one_building(self):
        placement = self.first.campus_assignments.get()
        placement.academic_year = None
        placement.save(update_fields=["academic_year"])
        self.assertIsNone(self.first.current_enrollment)
        self.client.force_login(self.staff)
        url, data, rooms = self.recommendation()
        token = rooms[0].options[1]["token"]
        self.assertFalse(AllocationRequest.objects.exists())
        self.assertEqual(self.client.post(url, {**data, "action": "reserve", "recommendation": token}).status_code, 403)
        self.assertEqual(self.commit_workspace_review(
            url, {**data, "recommendation": token}, action="confirm_save",
        ).status_code, 302)
        proposal = AllocationRequest.objects.get()
        self.assertEqual(proposal.members.get().assigned_bed, self.beds[1])
        self.assertFalse(Assignment.objects.exists())
        self.approve("recommended-allocation-confirm", proposal)
        self.assertEqual(Assignment.objects.get(student=self.first).bed, self.beds[1])

        manual = self.schedule(method="MANUAL", students=[self.second.pk])
        self.client.force_login(self.manager)
        choose = self.client.post(url, {**manual, "choose_room": self.room.pk})
        self.assertContains(choose, "Review allocation")
        self.assertNotContains(choose, 'value="confirm_reserve"')
        self.assertEqual(self.commit_workspace_review(url, {
            **manual, "selected_room": self.room.pk,
            f"bed_{self.second.pk}": self.beds[0].pk,
        }).status_code, 302)
        self.assertEqual(Assignment.objects.get(student=self.second).bed, self.beds[0])
        self.assertEqual(AllocationRequest.objects.get(allocation_strategy="MANUAL").status, "COMPLETED")

        another = make_student("TEST103", self.campus, self.year, building=self.building, actor=self.admin)
        automatic_room = RoomService.create_room(actor=self.admin, floor=self.floor)
        self.client.force_login(self.staff)
        automatic = self.schedule(method="AUTOMATIC", students=[another.pk], action="reserve")
        forged = self.client.post(url, {**automatic, "bed_id": self.beds[0].pk})
        self.assertContains(forged, "Automatic allocation selects beds for you.")
        self.assertFalse(Assignment.objects.filter(student=another).exists())
        self.assertEqual(self.commit_workspace_review(url, automatic).status_code, 302)
        assignment = Assignment.objects.get(student=another)
        self.assertEqual(assignment.bed.room, automatic_room)
        self.assertEqual(assignment.allocation_member.allocation_request.allocation_strategy, "AUTOMATIC")

    def test_reviewed_campus_grace_is_stale_but_explicit_zero_survives_default_change(self):
        self.client.force_login(self.manager)
        url = allocation_url("allocation-new")
        data = self.schedule(method="AUTOMATIC", students=[self.first.pk], grace_period_days="")
        Campus.objects.filter(pk=self.campus.pk).update(default_check_in_grace_period_days=3)
        review = self.client.post(url, {**data, "action": "configure_method"})
        self.assertContains(review, "3 days (campus default)")
        Campus.objects.filter(pk=self.campus.pk).update(default_check_in_grace_period_days=4)
        stale = self.client.post(url, {
            **data, "action": "confirm_reserve", "exact_review": review.context["review"]["exact_snapshot"],
        })
        self.assertContains(stale, "campus default changed")
        self.assertFalse(Assignment.objects.exists())
        self.assertEqual(self.commit_workspace_review(url, {**data, "grace_period_days": 0}).status_code, 302)
        self.assertEqual(Assignment.objects.get().grace_period_days, 0)

    def test_saved_proposal_and_assignment_keep_reviewed_campus_grace(self):
        self.client.force_login(self.staff)
        Campus.objects.filter(pk=self.campus.pk).update(default_check_in_grace_period_days=3)
        url, data, rooms = self.recommendation(grace_period_days="")
        result = self.commit_workspace_review(
            url, {**data, "recommendation": rooms[0].options[0]["token"]}, action="confirm_save",
        )
        self.assertEqual(result.status_code, 302)
        proposal = AllocationRequest.objects.get()
        self.assertEqual(proposal.grace_period_days, 3)
        Campus.objects.filter(pk=self.campus.pk).update(default_check_in_grace_period_days=5)
        self.approve("recommended-allocation-confirm", proposal)
        self.assertEqual(Assignment.objects.get().grace_period_days, 3)

    def test_ranked_recommendation_does_not_substitute_a_stale_bed(self):
        upper = Floor.objects.create(building=self.building, floor_number=2, max_rooms_per_floor=2)
        upper_room = RoomService.create_room(actor=self.admin, floor=upper)
        self.client.force_login(self.admin)
        url, data, rooms = self.recommendation(floor_preference="higher", preferred_capacity=2)
        self.assertEqual([room.pk for room in rooms], [upper_room.pk, self.room.pk])
        choice = rooms[0].options[0]
        bed = choice["mapping"][0][1]
        self.assertFalse(AllocationRequest.objects.exists())
        Bed.objects.filter(pk=bed.pk).update(status=Bed.Status.MAINTENANCE)
        stale = self.client.post(url, {**data, "action": "reserve", "recommendation": choice["token"]})
        self.assertContains(stale, "Bed availability changed")
        self.assertFalse(AllocationRequest.objects.exists())
        self.assertFalse(Assignment.objects.exists())
        fresh = stale.context["review"]["page"][0].options[0]
        self.assertEqual(self.commit_workspace_review(url, {
            **data, "recommendation": fresh["token"],
        }).status_code, 302)
        self.assertEqual(Assignment.objects.get().bed, fresh["mapping"][0][1])

    def test_workspace_campus_scope_and_stale_destination(self):
        other_campus = self.outsider.campus_assignments.get().campus
        other_building = Building.objects.create(
            campus=other_campus, name=self.building.name, code=self.building.code,
            building_number=self.building.building_number,
            student_population=self.building.student_population, gender_policy=self.building.gender_policy,
            max_floors=self.building.max_floors, default_bed_configuration=self.building.default_bed_configuration,
        )
        self.client.force_login(self.admin)
        url = allocation_url("allocation-new")
        general = self.client.get(url)
        self.assertIsNone(general.context["form"]["campus"].value())
        self.assertEqual(set(general.context["form"].fields["campus"].queryset), {self.campus, other_campus})
        profile = self.client.get(url, {"student": self.first.pk, "expected_check_in": self.day})
        self.assertEqual(profile.context["form"]["campus"].value(), self.campus.pk)
        self.assertEqual(profile.context["form"]["building_id"].value(), self.building.pk)
        self.assertEqual(profile.context["roster"], [(str(self.first.pk), self.first)])
        campus_only = self.client.get(url, {"student": self.outsider.pk, "expected_check_in": self.day})
        self.assertEqual(campus_only.context["form"]["campus"].value(), other_campus.pk)
        self.assertIsNone(campus_only.context["form"]["building_id"].value())

        data = self.schedule(method="MANUAL", students=[self.first.pk])
        preview = self.client.post(url, {**data, "choose_room": self.room.pk})
        token = preview.context["workspace_destination"]
        self.assertTrue(token)
        selection = {"workspace_destination": token, "selected_room": self.room.pk,
                     f"bed_{self.first.pk}": self.beds[0].pk}
        changed_date = self.client.post(url, {
            **data, **selection, "action": "accommodation",
            "expected_check_out": self.day + timedelta(days=7),
        })
        self.assertFalse(changed_date.context["saved_beds"])
        self.assertFalse(changed_date.context["saved_room"])
        self.assertEqual(changed_date.context["roster"], [(str(self.first.pk), self.first)])

        changed_campus = self.client.post(url, {
            **data, **selection, "action": "find", "campus": other_campus.pk,
            "building_id": other_building.pk,
        })
        self.assertEqual(changed_campus.context["roster"], [(str(self.first.pk), None)])
        self.assertFalse(changed_campus.context["saved_beds"])
        self.assertFalse(changed_campus.context["saved_room"])
        forged = self.client.post(url, {**data, "campus": other_campus.pk})
        self.assertTrue(forged.context["form"].has_error("building_id"))
        self.assertFalse(forged.context["candidate_page"].object_list)

        self.client.force_login(self.staff)
        forged = self.client.post(url, {**data, "campus": other_campus.pk, "building_id": other_building.pk})
        self.assertTrue(forged.context["form"].has_error("building_id"))
        self.assertEqual(list(forged.context["form"].fields["campus"].queryset), [self.campus])
        self.assertFalse(Assignment.objects.exists())

    def test_roster_pagination_and_exact_institutional_ids(self):
        last = None
        for index in range(102):
            last = make_student(
                f"{index:08d}", self.campus, self.year, building=self.building, actor=self.admin,
            )
        self.client.force_login(self.staff)
        url = allocation_url("allocation-new")
        context = {"building_id": self.building.pk, "expected_check_in": self.day}
        first = self.client.get(url, context)
        self.assertNotContains(first, last.student_id)
        self.assertContains(self.client.get(url, {**context, "candidate_page": 3}), last.student_id)
        exact = self.client.get(url, {**context, "q": last.student_id})
        self.assertEqual([student.pk for student in exact.context["candidate_page"]], [last.pk])
        self.assertNotContains(self.client.get(url, {**context, "q": self.outsider.student_id}), self.outsider.full_name)
        self.assertNotContains(self.client.get(url, {**context, "expected_check_in": self.day - timedelta(days=1)}), self.first.student_id)
        preview = self.client.post(url, self.schedule(method="AUTOMATIC", students=[last.pk]))
        self.assertEqual(preview.context["review"]["students"], [last])
        self.assertFalse(Assignment.objects.exists())

    def test_roster_query_count_does_not_grow_with_the_page(self):
        from django.test.utils import CaptureQueriesContext

        self.client.force_login(self.staff)
        url = allocation_url("allocation-new")
        context = {"building_id": self.building.pk, "expected_check_in": self.day}
        with CaptureQueriesContext(connection) as small:
            page = self.client.get(url, context)
        self.assertEqual(len(page.context["candidate_page"]), 2)

        for index in range(49):
            make_student(f"PERF{index:03}", self.campus, self.year, building=self.building, actor=self.admin)
        with CaptureQueriesContext(connection) as large:
            page = self.client.get(url, context)
        self.assertEqual(len(page.context["candidate_page"]), 50)
        self.assertEqual(page.context["candidate_page"].paginator.count, 51)
        self.assertLessEqual(len(large), len(small))

    def test_guided_roster_preserves_selections_across_pages_search_and_errors(self):
        for index in range(51):
            make_student(f"D5{index:03d}", self.campus, self.year, building=self.building, actor=self.admin)
        self.client.force_login(self.staff)
        url = allocation_url("allocation-new")
        data = self.schedule(method="AUTOMATIC")
        initial = self.client.get(url, {**data, "student": self.first.pk})
        self.assertEqual(initial.context["roster"], [(str(self.first.pk), self.first)])
        page = self.client.post(url, {**data, "candidate_page": 2, "students": [self.first.pk]})
        self.assertEqual(page.context["candidate_page"].number, 2)
        first_page_student = self.client.get(url, data).context["candidate_page"][0]
        self.assertNotIn(first_page_student, page.context["candidate_page"].object_list)
        ids = [first_page_student.pk, self.first.pk]
        search = self.client.post(url, {**data, "action": "find", "q": "Fictional TEST102", "students": ids})
        self.assertEqual(list(search.context["candidate_page"]), [self.second])
        self.assertEqual(search.context["off_page_students"], list(map(str, ids)))
        accommodation = self.client.post(url, {**data, "action": "accommodation", "students": ids})
        self.assertEqual(accommodation.context["current_step"], 2)
        automatic = self.client.post(url, {**data, "action": "configure_method", "students": ids})
        self.assertEqual(automatic.context["current_step"], 3)
        self.assertContains(automatic, "CampusDorm will choose suitable beds")
        edited = self.client.post(url, {**data, "action": "edit", "students": ids})
        self.assertEqual(edited.context["current_step"], 1)
        self.assertEqual(len(edited.context["roster"]), 2)
        invalid = self.client.post(url, {**data, "action": "accommodation", "students": ids, "check_in_deadline": ""})
        self.assertEqual(len(invalid.context["roster"]), 2)
        self.assertTrue(invalid.context["form"].has_error("check_in_deadline"))
        too_early = self.client.post(url, {
            **data, "action": "accommodation", "students": ids, "expected_check_in": self.day - timedelta(days=1),
        })
        self.assertContains(too_early, "Some selections are no longer eligible")
        removed = self.client.post(url, {**data, "remove_student": self.first.pk, "students": ids})
        self.assertEqual([value for value, _ in removed.context["roster"]], [str(first_page_student.pk)])
        cleared = self.client.post(url, {**data, "action": "clear_students", "students": ids})
        self.assertFalse(cleared.context["roster"])
        self.assertFalse(AllocationRequest.objects.exists())

    def test_select_visible_is_bounded_and_modified_rosters_are_rejected(self):
        for index in range(50):
            make_student(f"D5{index:03d}", self.campus, self.year, building=self.building, actor=self.admin)
        self.client.force_login(self.staff)
        url = allocation_url("allocation-new")
        data = self.schedule(method="AUTOMATIC")
        first_page = self.client.get(url, data)
        selected = self.client.post(url, {
            **data, "action": "select_visible", "visible_roster": first_page.context["visible_roster"],
        })
        ids = [identifier for identifier, _ in selected.context["roster"]]
        self.assertEqual(len(ids), 50)
        second_page = self.client.post(url, {**data, "candidate_page": 2, "students": ids})
        capped = self.client.post(url, {
            **data, "action": "select_visible", "roster_page_current": 2, "students": ids,
            "visible_roster": second_page.context["visible_roster"],
        })
        self.assertContains(capped, "would exceed 50")
        self.assertEqual([identifier for identifier, _ in capped.context["roster"]], ids)
        changed_date = self.client.post(url, {
            **data, "expected_check_in": self.day - timedelta(days=1), "action": "select_visible",
            "visible_roster": first_page.context["visible_roster"],
        })
        self.assertContains(changed_date, "The building or arrival changed")
        self.assertFalse(changed_date.context["roster"])
        overflow = self.client.post(url, {**data, "action": "reserve", "students": [*ids, self.first.pk]})
        self.assertContains(overflow, "Select up to 50 students")
        tampered = self.client.post(url, {**data, "action": "reserve", "students": [self.outsider.pk, "invalid"]})
        self.assertContains(tampered, "Some selections are no longer eligible")
        self.assertNotContains(tampered, self.outsider.full_name)
        foreign_building = Building.objects.create(
            campus=self.campus, name="Other Hall", code="OTHERD5", building_number="12",
            student_population=self.building.student_population, gender_policy=self.building.gender_policy,
            max_floors=4, default_bed_configuration=self.building.default_bed_configuration,
        )
        scoped = self.client.post(url, {**data, "action": "find", "building_id": foreign_building.pk})
        self.assertEqual(scoped.context["candidate_page"].paginator.count, 0)
        self.assertFalse(AllocationRequest.objects.exists())

    def test_guided_manual_rejects_duplicate_beds_and_requires_the_reviewed_mapping(self):
        self.client.force_login(self.manager)
        url = allocation_url("allocation-new")
        data = self.schedule(method="MANUAL", students=[self.first.pk, self.second.pk], selected_room=self.room.pk)
        mapping = {f"bed_{self.first.pk}": self.beds[0].pk, f"bed_{self.second.pk}": self.beds[1].pk}
        duplicate = self.client.post(url, {
            **data, "action": "review_selection", **dict.fromkeys(mapping, self.beds[0].pk),
        })
        self.assertContains(duplicate, "Select a distinct bed for each student")
        reviewed = self.client.post(url, {**data, **mapping, "action": "review_selection"})
        self.assertContains(reviewed, "Reserve selected beds")
        self.assertFalse(AllocationRequest.objects.exists())
        snapshot = reviewed.context["review"]["exact_snapshot"]
        swapped = dict(zip(mapping, reversed(list(mapping.values())), strict=True))
        stale = self.client.post(url, {**data, **swapped, "action": "confirm_reserve", "exact_review": snapshot})
        self.assertContains(stale, "The bed selection changed")
        self.assertFalse(Assignment.objects.exists())
        confirmed = self.client.post(url, {**data, **mapping, "action": "confirm_reserve", "exact_review": snapshot})
        self.assertEqual(confirmed.status_code, 302)
        self.assertEqual(
            dict(Assignment.objects.values_list("student_id", "bed_id")),
            {self.first.pk: self.beds[0].pk, self.second.pk: self.beds[1].pk},
        )

    def test_proposal_drawer_uses_canonical_approval_and_signed_snapshot(self):
        self.client.force_login(self.staff)
        url, data, rooms = self.recommendation()
        self.commit_workspace_review(url, {**data, "recommendation": rooms[0].options[1]["token"]}, action="confirm_save")
        proposal = AllocationRequest.objects.get()
        approval_url = allocation_url("recommended-allocation-confirm", proposal.pk)
        headers = {"X-Record-Drawer": "allocation-proposal"}
        self.assertEqual(self.client.get(approval_url, headers=headers).status_code, 403)
        self.client.force_login(self.manager)
        drawer = self.client.get(approval_url, headers=headers)
        self.assertContains(drawer, "data-allocation-proposal")
        self.assertContains(drawer, f'action="{approval_url}"')
        self.assertIn("X-Record-Drawer", drawer.headers["Vary"])
        snapshot = drawer.context["form"]["snapshot"].value()
        proposal.members.update(assigned_bed=self.beds[0])
        rejected = self.client.post(approval_url, {"snapshot": snapshot})
        self.assertContains(rejected, "Reload the proposal before approving again")
        self.assertFalse(Assignment.objects.exists())

    def test_guided_strategy_outcomes_for_each_role(self):
        url = allocation_url("allocation-new")
        for index, actor in enumerate((self.staff, self.manager, self.admin), 1):
            floor = Floor.objects.create(building=self.building, floor_number=index + 1, max_rooms_per_floor=3)
            room = RoomService.create_room(actor=self.admin, floor=floor)
            for method in ("AUTOMATIC", "RECOMMENDED", "MANUAL"):
                with self.subTest(role=index, method=method):
                    student = make_student(f"D5R{index}{method[:3]}", self.campus, self.year,
                                           building=self.building, actor=self.admin)
                    self.client.force_login(actor)
                    data = self.schedule(method=method, students=[student.pk])
                    assignments_before = Assignment.objects.count()
                    if method == "AUTOMATIC":
                        reviewed = self.client.post(url, {**data, "action": "configure_method"})
                        self.assertContains(reviewed, "Reserve beds")
                        action = "confirm_reserve"
                    elif method == "RECOMMENDED":
                        alternatives = self.client.post(url, {**data, "action": "configure_method"})
                        concrete = alternatives.context["review"]["page"][0].options[0]
                        data["recommendation"] = concrete["token"]
                        bed = concrete["mapping"][0][1]
                        reviewed = self.client.post(url, {**data, "action": "review_selection"})
                    else:
                        bed = room.beds.order_by("position").last()
                        if Assignment.objects.filter(bed=bed).exists():
                            room = RoomService.create_room(actor=self.admin, floor=floor)
                            bed = room.beds.last()
                        data.update(selected_room=room.pk, **{f"bed_{student.pk}": bed.pk})
                        reviewed = self.client.post(url, {**data, "action": "review_selection"})
                    if method != "AUTOMATIC":
                        action = "confirm_save" if actor == self.staff else "confirm_reserve"
                        self.assertContains(reviewed, "Submit for approval" if actor == self.staff else "Reserve selected beds")
                    data["exact_review"] = reviewed.context["review"]["exact_snapshot"]
                    self.assertEqual(Assignment.objects.count(), assignments_before)
                    self.assertFalse(AllocationRequestMember.objects.filter(student=student).exists())
                    result = self.client.post(url, {**data, "action": action})
                    self.assertEqual(result.status_code, 302)
                    member = AllocationRequestMember.objects.get(student=student)
                    if method != "AUTOMATIC":
                        self.assertEqual(member.assigned_bed, bed)
                    self.assertEqual(Assignment.objects.filter(student=student).exists(), action != "confirm_save")

    def test_failed_second_reservation_rolls_back_group_and_request(self):
        save = Assignment.save

        def fail_second_reservation(record, *args, **kwargs):
            if record.student_id == self.second.pk:
                raise ConflictError("Could not reserve the second bed.")
            return save(record, *args, **kwargs)

        with patch.object(Assignment, "save", fail_second_reservation):
            with self.assertRaises(ConflictError):
                AllocationService.execute_automatic_group_allocation(
                    actor=self.staff, building=self.building, students=[self.first, self.second],
                    expected_check_in=self.day, check_in_deadline=self.day,
                )
        self.assertFalse(AllocationRequest.objects.exists())
        self.assertFalse(AllocationRequestMember.objects.exists())
        self.assertFalse(Assignment.objects.exists())

    def test_directory_filters_keep_member_counts_and_role_scope(self):
        self.client.force_login(self.staff)
        url = allocation_url("recommended-allocation-prepare")
        data = self.schedule(method="RECOMMENDED", students=[self.first.pk, self.second.pk])
        page = self.client.post(url, data).context["review"]["page"]
        self.commit_workspace_review(url, {**data, "recommendation": page[0].options[0]["token"]}, action="confirm_save")
        allocation = AllocationRequest.objects.get()
        self.client.force_login(self.admin)
        directory = allocation_url("allocation-request-list")
        self.building.campus.refresh_from_db()
        other = Campus.objects.get(code="OTHER")
        duplicate = Building.objects.create(
            campus=other, name=self.building.name, code=self.building.code,
            building_number=self.building.building_number, max_floors=self.building.max_floors,
            default_bed_configuration=self.building.default_bed_configuration,
        )
        result = self.client.get(directory, {"q": "Fictional", "building": self.building.pk})
        self.assertContains(result, "2 proposed")
        self.assertContains(result, self.building.campus.name)
        self.assertContains(result, other.name)
        self.assertEqual(list(result.context["allocation_requests"]), [allocation])
        self.assertEqual(list(self.client.get(directory, {"q": allocation.pk}).context["allocation_requests"]), [allocation])
        self.client.force_login(self.staff)
        self.assertNotContains(self.client.get(directory, {"building": duplicate.pk}), other.name)

    def test_automatic_individual_and_student_scope(self):
        self.assertEqual(self.configure("AUTOMATIC").status_code, 302)
        self.client.force_login(self.staff)
        url = allocation_url("automatic-allocation")
        page = self.client.get(url, {"building_id": self.building.pk, "expected_check_in": self.day}, follow=True)
        self.assertContains(page, self.first.student_id)
        self.assertNotContains(page, self.outsider.student_id)
        forged = self.client.post(url, self.schedule(student_id=self.outsider.pk))
        self.assertIn("student_id", forged.context["form"].errors)
        response = self.commit_legacy_review(url, self.schedule(student_id=self.first.pk))
        assignment = Assignment.objects.get(student=self.first)
        self.assertRedirects(response, allocation_url("assignment-detail", assignment.pk))
        self.assertEqual(assignment.status, Assignment.Status.RESERVED)
        self.assertEqual(assignment.allocation_member.allocation_request.allocation_strategy, "AUTOMATIC")
        directory = allocation_url("assignment-list")
        self.assertContains(self.client.get(directory, {"q": self.first.student_id}), self.first.student_id)
        self.assertEqual(list(self.client.get(directory, {"q": self.outsider.student_id}).context["assignments"]), [])
        self.client.force_login(self.admin)
        self.assertEqual(
            list(self.client.get(directory, {"status": "RESERVED", "campus": self.campus.pk}).context["assignments"]),
            [assignment],
        )
        self.assertEqual(list(self.client.get(directory, {"building": "unknown"}).context["assignments"]), [])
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
        self.assertTrue(self.commit_legacy_review(url, group).context["form"].non_field_errors())
        self.assertFalse(AllocationRequest.objects.exists())

        response = self.commit_legacy_review(url, {**group, "allow_partial": "on"})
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
        url, data, rooms = self.recommendation(route="recommended-allocation-prepare")
        response = self.commit_workspace_review(url, {**data, "recommendation": rooms[0].options[0]["token"]}, action="confirm_save")
        request = AllocationRequest.objects.get()
        self.assertRedirects(response, allocation_url("allocation-request-detail", request.pk))
        self.assertFalse(Assignment.objects.exists())
        self.assertEqual(self.client.get(allocation_url("recommended-allocation-confirm", request.pk)).status_code, 403)
        self.assertRedirects(self.client.post(allocation_url("recommended-allocation-refresh", request.pk)), response.url)
        Building.objects.filter(pk=self.building.pk).update(allocation_strategy="MANUAL")
        self.assertEqual(self.configure("AUTOMATIC", self.manager).status_code, 302)
        self.building.refresh_from_db()
        self.assertEqual(self.building.allocation_strategy, "MANUAL")
        building_form = self.client.get(reverse("accommodation:building-update", args=[self.building.pk]))
        self.assertNotContains(building_form, 'name="allocation_strategy"')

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
        self.assertContains(self.client.get(prepare, follow=True), "New allocation")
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
        self.assertEqual(self.commit_legacy_review(prepare, payload).status_code, 302)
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
        self.assertEqual(self.commit_legacy_review(prepare, payload).status_code, 302)
        first = AllocationRequest.objects.get()
        self.assertEqual(self.client.post(allocation_url("allocation-request-reject", first.pk)).status_code, 403)
        self.assertEqual(self.client.post(allocation_url("allocation-request-cancel", first.pk), {
            "reason": "Requester cancelled",
        }).status_code, 302)
        first.refresh_from_db()
        self.assertEqual(first.status, AllocationRequest.Status.CANCELLED)

        self.assertEqual(self.commit_legacy_review(prepare, payload).status_code, 302)
        second = AllocationRequest.objects.exclude(pk=first.pk).get()
        self.client.force_login(self.manager)
        self.assertEqual(self.client.post(allocation_url("allocation-request-reject", second.pk), {
            "reason": "Manager rejected",
        }).status_code, 302)
        second.refresh_from_db()
        self.assertEqual(second.status, AllocationRequest.Status.REJECTED)
        self.assertFalse(Assignment.objects.exists())

        self.client.force_login(self.staff)
        self.assertEqual(self.commit_legacy_review(prepare, payload).status_code, 302)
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
        BookingRequest.objects.filter(pk=booking.pk).update(
            status=BookingRequest.Status.APPROVED, decided_by=self.manager, decided_at=now,
        )
        allocation = AllocationRequest.objects.create(
            request_type="INDIVIDUAL", source=AllocationRequest.Source.BOOKING,
            booking_request=booking, allocation_strategy="MANUAL", building=self.building,
            expected_check_in=self.day, check_in_deadline=self.day, requested_by=self.manager,
        )
        allocation.members.create(student=self.second)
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
        BookingService.prepare_solo_allocation(actor=self.manager, booking_id=booking.pk, selected_bed_id=self.beds[0].pk)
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
        unavailable = self.commit_legacy_review(url, self.schedule(student_id=self.first.pk))
        self.assertTrue(unavailable.context["form"].non_field_errors())
        self.first.eligibility_status = Student.EligibilityStatus.INELIGIBLE
        self.first.save(update_fields=["eligibility_status"])
        ineligible = self.client.post(url, self.schedule(student_id=self.first.pk))
        self.assertIn("student_id", ineligible.context["form"].errors)
        self.assertFalse(AllocationRequest.objects.exists())
        self.assertFalse(Assignment.objects.exists())


class AllocationContentionTests(TransactionTestCase):
    def test_contextual_confirmations_serialize_with_institutional_authorization(self):
        actor = User.objects.create_superuser(email="authorization-race@example.test", password="OnlyTestFixtures!")
        building = make_hierarchy().building
        year = make_year(building)
        day = year.start_date + timedelta(days=9)
        student = make_student("AUTHRACE", building.campus, year)
        campus = student.campus_assignments.get()
        reviewed = ["building", f"{campus.pk}:{campus.updated_at.isoformat()}"]
        barrier = Barrier(2, timeout=10)

        def authorize():
            try:
                barrier.wait()
                establish_allocation_authorization(
                    actor=actor, student_id=student.pk, building=building, day=day,
                    reason="Concurrent review", reviewed=reviewed,
                )
                return "created"
            except ConflictError:
                return "stale"
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=2) as pool:
            attempts = [pool.submit(authorize) for _ in range(2)]
            self.assertCountEqual([attempt.result(timeout=20) for attempt in attempts], ["created", "stale"])
        self.assertEqual(campus.building_placements.count(), 1)
        self.assertFalse(Assignment.objects.exists())

    def test_competing_automatic_allocations_cannot_reserve_the_same_bed(self):
        self.assert_one_reservation(same_student=False)

    def test_competing_automatic_allocations_cannot_reserve_twice_for_one_student(self):
        self.assert_one_reservation(same_student=True)

    def assert_one_reservation(self, *, same_student):
        self.assertEqual(connection.vendor, "postgresql")
        actor = User.objects.create_superuser(email="allocator-concurrency@example.test", password="OnlyTestFixtures!")
        floor = make_hierarchy()
        building = floor.building
        building.allocation_strategy = Building.AllocationStrategy.AUTOMATIC
        building.save(update_fields=["allocation_strategy"])
        room = RoomService.create_room(actor=actor, floor=floor)
        if not same_student:
            room.beds.filter(position=2).update(status=Bed.Status.MAINTENANCE)
        year = make_year(building)
        students = [make_student(code, building.campus, year, building=building, actor=actor) for code in ("RACE101", "RACE102")]
        if same_student:
            students = [students[0], students[0]]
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


class LifecycleFixtures:
    @classmethod
    def make_lifecycle_fixtures(cls):
        cls.admin = User.objects.create_superuser(
            email="lifecycle@example.test", password="OnlyTestFixtures!",
        )
        cls.floor = make_hierarchy()
        cls.building = cls.floor.building
        cls.building.allocation_strategy = Building.AllocationStrategy.AUTOMATIC
        cls.building.save(update_fields=["allocation_strategy"])
        cls.room = RoomService.create_room(actor=cls.admin, floor=cls.floor)
        cls.year = make_year(cls.building)
        cls.year.is_current = True
        cls.year.save(update_fields=["is_current"])
        cls.student = make_student("LIFECYCLE", cls.building.campus, cls.year, building=cls.building, actor=cls.admin)
        cls.manager = make_staff("LIFEMGR", cls.building, Staff.Role.BUILDING_MANAGER)
        cls.staff = make_staff("LIFEWORK", cls.building, Staff.Role.BUILDING_STAFF)
        cls.day = timezone.localdate(timezone=ZoneInfo(cls.building.campus.timezone))

    def reserve(self, student=None, *, days=0, grace=2, building=None):
        arrival = self.day + timedelta(days=days)
        return AllocationService.execute_automatic_allocation(
            actor=self.admin, student=student or self.student, building=building or self.building,
            expected_check_in=arrival, check_in_deadline=arrival, grace_period_days=grace,
        )

    def transfer_target(self, *, cross_campus=False, timezone_name=None):
        campus = self.building.campus
        if cross_campus:
            campus = Campus.objects.create(
                university=campus.university, name="Move Campus", code="MOVECAMP", country="CN",
                timezone=timezone_name or campus.timezone,
            )
        building = Building.objects.create(
            campus=campus, name="Move Hall", code="MOVEHALL", building_number="19", max_floors=4,
            default_bed_configuration=self.building.default_bed_configuration,
            gender_policy=self.building.gender_policy, student_population=self.building.student_population,
        )
        floor = Floor.objects.create(building=building, floor_number=1, max_rooms_per_floor=2)
        return RoomService.create_room(actor=self.admin, floor=floor).beds.get(position=1)

    def coordinated(self, source, destination):
        return TransferService.request_transfer(
            actor=self.admin, source_assignment=source, destination_bed=destination,
            reason="Verified move and institutional authorization", requested_move_date=self.day,
            authorize_placement=True, placement_academic_year=self.year,
        )

    def occupied(self):
        return AssignmentService.check_in(actor=self.staff, assignment=self.reserve())

    def destination(self, source):
        return self.room.beds.exclude(pk=source.bed_id).get()

    def transfer(self, source):
        return TransferService.request_transfer(
            actor=self.student.user, source_assignment=source,
            destination_bed=self.destination(source), reason="A quieter location",
            requested_move_date=self.day,
        )


class HousingLifecycleTests(LifecycleFixtures, TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.make_lifecycle_fixtures()

    def test_student_profile_links_follow_authorized_housing_decisions(self):
        profile = reverse("profiles:student-detail", args=[self.student.pk])
        self.client.force_login(self.admin)
        response = self.client.get(profile)
        actions = dict(response.context["accommodation"]["actions"])
        self.assertIn("Allocate accommodation", actions)
        entry = self.client.get(actions["Allocate accommodation"])
        self.assertEqual(entry.context["form"]["students"].value(), [self.student.pk])
        self.assertEqual(entry.context["selected_building"], self.building)
        self.assertIsNone(self.client.get(reverse("assignments:allocation-new"), {
            "building_id": self.building.pk, "expected_check_in": self.day, "student": 999999,
        }).context["form"]["students"].value())

        reservation = self.reserve()
        response = self.client.get(profile)
        actions = dict(response.context["accommodation"]["actions"])
        self.assertIn("View reservation", actions)
        self.assertEqual(actions["Check in"], allocation_url("assignment-check-in", reservation.pk))
        self.assertNotIn("Allocate accommodation", actions)

        self.client.force_login(self.student.user)
        self.assertNotIn("Check in", dict(self.client.get(profile).context["accommodation"]["actions"]))
        occupied = AssignmentService.check_in(actor=self.staff, assignment=reservation)
        response = self.client.get(profile)
        actions = dict(response.context["accommodation"]["actions"])
        self.assertIn("View current accommodation", actions)
        self.assertIn("Request checkout", actions)
        self.assertIn("Request transfer", actions)

        transfer = self.transfer(occupied)
        response = self.client.get(profile)
        actions = dict(response.context["accommodation"]["actions"])
        self.assertTrue(actions["View transfer"].endswith(f"#transfer-{transfer.pk}"))
        self.assertEqual(actions["Request transfer cancellation"], allocation_url(
            "transfer-cancellation-request", occupied.pk, transfer.pk,
        ))
        self.assertEqual(self.client.get(actions["Request transfer cancellation"]).status_code, 200)
        self.assertNotIn("Request transfer", actions)
        for actor in (self.manager, self.staff):
            self.client.force_login(actor)
            self.assertEqual(self.client.get(profile).status_code, 403)

        TransferService.cancel_transfer(actor=self.manager, transfer_request=transfer, reason="Fictional change of plans")
        checkout = AssignmentService.request_checkout(
            actor=self.student.user, assignment=occupied, requested_checkout_date=self.day,
        )
        AssignmentService.resolve_checkout_request(
            actor=self.manager, checkout_request=checkout, approve=True, departure_confirmed=True,
        )
        self.client.force_login(self.admin)
        response = self.client.get(profile)
        self.assertContains(response, "No current accommodation")
        self.assertIn("Allocate accommodation", dict(response.context["accommodation"]["actions"]))
        self.assertContains(self.client.get(response.context["accommodation"]["history_url"]), self.student.full_name)

    def test_student_profile_booking_link_requires_open_compatible_inventory(self):
        self.client.force_login(self.student.user)
        profile = reverse("profiles:student-detail", args=[self.student.pk])
        self.assertNotIn("Find accommodation", dict(self.client.get(profile).context["accommodation"]["actions"]))
        now = timezone.now()
        BookingPeriod.objects.create(
            building=self.building, name="Fictional housing intake",
            opens_at=now - timedelta(hours=1), closes_at=now + timedelta(days=1),
        )
        response = self.client.get(profile)
        next_step = dict(response.context["accommodation"]["actions"])["Find accommodation"]
        self.assertEqual(self.client.get(next_step).status_code, 200)
        Student.objects.filter(pk=self.student.pk).update(eligibility_status=Student.EligibilityStatus.PENDING)
        response = self.client.get(profile)
        self.assertContains(response, 'id="profile-readiness"')
        self.assertNotIn("Find accommodation", dict(response.context["accommodation"]["actions"]))

    def test_termination_rechecks_demoted_manager_with_cached_profile(self):
        assignment = self.occupied()
        profile = self.manager.staff_profile
        self.assertEqual(profile.role, Staff.Role.BUILDING_MANAGER)
        Staff.objects.filter(pk=profile.pk).update(role=Staff.Role.BUILDING_STAFF)

        with self.assertRaises(PermissionDenied):
            AssignmentService.terminate_assignment(
                actor=self.manager, assignment=assignment,
                reason="Resident departed", departure_confirmed=True,
            )
        assignment.refresh_from_db()
        self.assertEqual(assignment.status, Assignment.Status.CHECKED_IN)

        AssignmentService.terminate_assignment(
            actor=self.admin, assignment=assignment,
            reason="Resident departed", departure_confirmed=True,
        )
        assignment.refresh_from_db()
        self.assertEqual(assignment.status, Assignment.Status.TERMINATED)

    def test_student_current_distinguishes_a_proposal_from_a_destination_reservation(self):
        source = self.occupied()
        transfer = self.transfer(source)
        directory = allocation_url("assignment-list")
        self.client.force_login(self.student.user)
        pending = self.client.get(directory)
        self.assertContains(pending, "Current residence")
        self.assertContains(pending, "Proposed destination")
        self.assertNotContains(pending, "Transfer destination reservation")

        TransferService.approve_transfer(
            actor=self.manager, transfer_request=transfer, approved_move_date=self.day,
        )
        destination = Assignment.objects.get(transfer_request=transfer)
        approved = self.client.get(directory)
        self.assertEqual([row.pk for row in approved.context["assignments"]], [source.pk, destination.pk])
        self.assertContains(approved, "Current residence", count=1)
        self.assertContains(approved, "Transfer destination reservation", count=1)
        self.assertContains(approved, allocation_url("assignment-detail", destination.pk))
        self.assertNotContains(approved, allocation_url("assignment-check-in", destination.pk))

    def test_transfer_work_action_follows_actor_and_transfer_state(self):
        source = self.occupied()
        transfer = self.transfer(source)
        directory = allocation_url("assignment-list")
        review = allocation_url("transfer-decide", source.pk, transfer.pk)
        complete = allocation_url("transfer-complete", source.pk, transfer.pk)
        self.client.force_login(self.staff)
        self.assertNotContains(self.client.get(directory, {"work": "transfers"}), review)
        self.client.force_login(self.manager)
        response = self.client.get(directory, {"work": "transfers"})
        self.assertContains(response, review)
        self.assertContains(response, "Same building")
        self.assertNotContains(response, complete)
        TransferService.approve_transfer(
            actor=self.manager, transfer_request=transfer, approved_move_date=self.day,
        )
        response = self.client.get(directory, {"work": "transfers"})
        self.assertContains(response, complete)
        self.assertNotContains(response, review)

    def test_calendar_changes_preserve_reservation_occupancy_and_institutional_placement(self):
        from apps.profiles.student.services.academic_year_service import AcademicYearService
        next_year = AcademicYear.objects.create(
            name="Next reporting year", start_date=self.year.end_date + timedelta(days=1),
            end_date=self.year.end_date + timedelta(days=365),
        )
        placement = self.student.current_building_placement
        reservation = self.reserve()
        original_bed = reservation.bed_id
        AcademicYearService.set_current(actor=self.admin, academic_year=next_year)
        reservation.refresh_from_db()
        self.assertEqual(reservation.status, Assignment.Status.RESERVED)
        self.assertEqual(self.student.current_building_placement, placement)
        AssignmentService.check_in(actor=self.staff, assignment=reservation)
        AcademicYearService.set_current(actor=self.admin, academic_year=self.year)
        reservation.refresh_from_db()
        self.assertEqual((reservation.status, reservation.bed_id), (Assignment.Status.CHECKED_IN, original_bed))
        self.assertEqual(self.student.current_campus_assignment.pk, placement.campus_placement_id)

    def test_normal_check_in_scope_csrf_and_repeat(self):
        assignment = self.reserve()
        url = allocation_url("assignment-check-in", assignment.pk)
        detail = allocation_url("assignment-detail", assignment.pk)
        self.assertRedirects(self.client.get(url), f"{reverse('accounts:login')}?next={url}",
                             fetch_redirect_response=False)
        self.client.force_login(self.student.user)
        self.assertEqual(self.client.get(url).status_code, 403)
        self.assertEqual(self.client.post(url).status_code, 403)
        other_building = Building.objects.create(
            campus=self.building.campus, name="Other Hall", code="OTHER", building_number="12",
            default_bed_configuration=self.building.default_bed_configuration,
            max_floors=4,
        )
        foreign = make_staff("FOREIGNWK", other_building, Staff.Role.BUILDING_STAFF)
        self.client.force_login(foreign)
        self.assertEqual(self.client.get(url).status_code, 404)
        self.assertEqual(self.client.post(url).status_code, 404)
        csrf_client = Client(enforce_csrf_checks=True)
        csrf_client.force_login(self.staff)
        self.assertEqual(csrf_client.post(url).status_code, 403)
        self.client.force_login(self.staff)
        self.assertContains(self.client.get(detail), url)
        self.assertContains(self.client.get(allocation_url("assignment-list"), {"work": "arrivals"}), detail)
        self.assertContains(self.client.get(url), "Check in")
        self.assertContains(self.client.post(url), "Confirm the student’s physical arrival")
        assignment.refresh_from_db()
        self.assertEqual(assignment.status, Assignment.Status.RESERVED)
        self.assertRedirects(self.client.post(url, {"arrival_confirmed": "on"}), detail)
        assignment.refresh_from_db()
        self.assertEqual(assignment.status, Assignment.Status.CHECKED_IN)
        self.assertIsNone(assignment.early_check_in_approved_by)
        self.assertEqual(assignment.bed.status, Bed.Status.AVAILABLE)
        self.assertFalse(self.room.available_beds.filter(pk=assignment.bed_id).exists())
        self.assertEqual(self.client.get(url).status_code, 409)
        self.assertContains(self.client.post(url, {"arrival_confirmed": "on"}), "The assignment must be reserved")

    def test_early_check_in_enforces_review_and_inventory_before_transition(self):
        assignment = self.reserve(days=1)
        url = allocation_url("assignment-check-in", assignment.pk)
        self.client.force_login(self.manager)
        self.assertContains(self.client.get(url), "This is an early arrival")
        self.assertContains(self.client.post(url, {"arrival_confirmed": "on"}), "requires explicit approval")
        AssignmentService.flag_eligibility_review(student=self.student)
        self.assertEqual(self.client.get(url).status_code, 409)
        self.assertContains(self.client.post(url, {"arrival_confirmed": "on", "approve_early": "true"}), "eligibility reviews")
        review_url = allocation_url("eligibility-decide", assignment.pk)
        self.client.force_login(self.staff)
        self.assertEqual(self.client.get(review_url).status_code, 403)
        self.client.force_login(self.manager)
        self.assertContains(self.client.get(review_url), "Decide eligibility review")
        self.assertEqual(self.client.post(review_url, {"approve": "approve"}).status_code, 302)
        Bed.objects.filter(pk=assignment.bed_id).update(status=Bed.Status.MAINTENANCE)
        self.assertContains(self.client.post(url, {"arrival_confirmed": "on", "approve_early": "true"}), "bed is unavailable")
        Bed.objects.filter(pk=assignment.bed_id).update(status=Bed.Status.AVAILABLE)
        self.assertEqual(self.client.post(url, {"arrival_confirmed": "on", "approve_early": "true"}).status_code, 302)
        assignment.refresh_from_db()
        self.assertEqual(assignment.early_check_in_approved_by, self.manager)
        self.assertIsNotNone(assignment.actual_check_in)

    def test_check_in_drawer_revalidates_and_returns_to_filtered_queue(self):
        assignment = self.reserve()
        queue = reverse("assignments:assignment-list", query={"work": "arrivals", "q": self.student.student_id, "page": 1})
        action = reverse("assignments:assignment-check-in", args=[assignment.pk], query={"queue": queue})
        self.client.force_login(self.staff)
        listing = self.client.get(queue)
        self.assertContains(listing, 'data-record-drawer="housing"')
        self.assertContains(listing, 'data-record-drawer="housing-action"')
        invalid = self.client.post(action, {}, HTTP_X_RECORD_DRAWER="housing-action")
        self.assertContains(invalid, "Confirm the student’s physical arrival", status_code=422)
        self.assertContains(invalid, "data-housing-action-fragment", status_code=422)
        assignment.refresh_from_db()
        self.assertEqual(assignment.status, Assignment.Status.RESERVED)

        confirmed = {"arrival_confirmed": "on"}
        response = self.client.post(action, confirmed, HTTP_X_RECORD_DRAWER="housing-action")
        self.assertEqual(response.json(), {"location": queue})
        assignment.refresh_from_db()
        self.assertEqual(assignment.status, Assignment.Status.CHECKED_IN)
        arrived_at = assignment.actual_check_in
        self.assertEqual(self.client.get(queue).status_code, 200)

        response = self.client.post(action, confirmed, HTTP_X_RECORD_DRAWER="housing-action")
        self.assertContains(response, "The assignment must be reserved", status_code=422)
        assignment.refresh_from_db()
        self.assertEqual(assignment.actual_check_in, arrived_at)

    def test_native_reservation_cancellation_rejects_external_queue_return(self):
        assignment = self.reserve()
        action = reverse(
            "assignments:reservation-cancel", args=[assignment.pk],
            query={"queue": "https://outside.example" + reverse("assignments:assignment-list")},
        )
        self.client.force_login(self.student.user)
        self.assertRedirects(
            self.client.post(action, {"reason": "Fictional schedule changed"}),
            allocation_url("assignment-detail", assignment.pk),
        )
        assignment.refresh_from_db()
        self.assertEqual(assignment.status, Assignment.Status.CANCELLED)
        self.assertTrue(self.room.available_beds.filter(pk=assignment.bed_id).exists())

    def test_actual_arrival_rechecks_dated_authorization_and_keeps_reservation(self):
        from apps.profiles.models import StudentBuildingPlacement

        reservation = self.reserve(days=1)
        placement = self.student.current_building_placement
        StudentBuildingPlacement.objects.filter(pk=placement.pk).update(start_date=self.day + timedelta(days=1))
        with self.assertRaisesMessage(ConflictError, "arrival date"):
            AssignmentService.check_in(actor=self.manager, assignment=reservation, approve_early=True)

        StudentBuildingPlacement.objects.filter(pk=placement.pk).update(
            start_date=self.day - timedelta(days=2), end_date=self.day,
        )
        with self.assertRaisesMessage(ConflictError, "arrival date"):
            AssignmentService.check_in(actor=self.manager, assignment=reservation, approve_early=True)
        reservation.refresh_from_db()
        self.assertEqual(reservation.status, Assignment.Status.RESERVED)
        self.assertIsNone(reservation.actual_check_in)

    def test_awaiting_group_consent_blocks_placement_and_links_booking(self):
        from apps.bookings.services.roommate_group_service import save_roommate_group

        invitee = make_student("LIFEGROUP", self.building.campus, self.year, building=self.building, actor=self.admin)
        group = save_roommate_group(actor=self.student.user, name="Fixture group", roommate_numbers={invitee.student_id})
        now = timezone.now()
        period = BookingPeriod.objects.create(
            building=self.building, academic_year=self.year, name="Lifecycle intake",
            opens_at=now - timedelta(hours=1), closes_at=now + timedelta(hours=1),
        )
        student_ids = [self.student.pk, invitee.pk]
        booking = BookingService.submit_group(
            actor=self.student.user, group_id=group.pk, expected_student_ids=student_ids,
            room_id=self.room.pk, period_id=period.pk, planned_check_in=self.day,
            beds_by_student=dict(zip(student_ids, self.room.beds.order_by("position").values_list("pk", flat=True))),
        )
        self.assertFalse(BookingHold.objects.filter(participant__booking=booking).exists())
        placement = invitee.current_building_placement
        url = reverse("profiles:student-building-placements", args=[invitee.pk])
        self.client.force_login(self.admin)
        data = {"action": "end", "placement": placement.pk, "effective_date": self.day, "reason": "Verified change"}
        blocked = self.client.post(url, data)
        self.assertContains(blocked, reverse("bookings:staff_booking_detail", args=[self.building.pk, booking.pk]))
        self.assertContains(blocked, "Resolve the open housing records")
        BookingService.respond_to_group_invitation(actor=invitee.user, booking_id=booking.pk, accept=False)
        self.assertRedirects(self.client.post(url, data), url)

    def test_occupied_mismatch_remains_visible_and_allows_verified_departure(self):
        from apps.profiles.student.services.building_placement_service import BuildingPlacementService

        source = self.occupied()
        placement = self.student.current_building_placement
        BuildingPlacementService.end(
            actor=self.admin, student=self.student, placement_id=placement.pk,
            end_date=self.day, reason="Separately verified placement end",
        )
        source.refresh_from_db()
        self.assertEqual(source.status, Assignment.Status.CHECKED_IN)
        self.client.force_login(self.staff)
        self.assertContains(self.client.get(allocation_url("assignment-detail", source.pk)), "current building authorization differs")
        checkout = AssignmentService.request_checkout(
            actor=self.student.user, assignment=source, requested_checkout_date=self.day,
        )
        AssignmentService.resolve_checkout_request(
            actor=self.manager, checkout_request=checkout, approve=True, departure_confirmed=True,
        )
        source.refresh_from_db()
        self.assertEqual(source.status, Assignment.Status.CHECKED_OUT)

    def test_check_in_rechecks_position_and_population(self):
        reservation = self.reserve()
        Bed.objects.filter(pk=reservation.bed_id).update(position=3)
        with self.assertRaisesMessage(ConflictError, "configured capacity"):
            AssignmentService.check_in(actor=self.staff, assignment=reservation)
        Bed.objects.filter(pk=reservation.bed_id).update(position=1)
        Building.objects.filter(pk=self.building.pk).update(student_population=Building.StudentPopulation.CHINESE)
        with self.assertRaisesMessage(ConflictError, "population policy"):
            AssignmentService.check_in(actor=self.staff, assignment=reservation)
        reservation.refresh_from_db()
        self.assertEqual(reservation.status, Assignment.Status.RESERVED)

    def test_placement_conflict_links_reservation_and_explicit_resolution(self):
        reservation = self.reserve()
        placement = self.student.current_building_placement
        url = reverse("profiles:student-building-placements", args=[self.student.pk])
        data = {"action": "end", "placement": placement.pk, "effective_date": self.day, "reason": "Verified end"}
        self.client.force_login(self.staff)
        self.assertEqual(self.client.get(url).status_code, 403)
        self.client.force_login(self.admin)
        blocked = self.client.post(url, data)
        self.assertContains(blocked, allocation_url("assignment-detail", reservation.pk))
        self.assertContains(blocked, "Resolve the open housing records")
        AssignmentService.cancel_reservation(actor=self.admin, assignment=reservation, reason="Verified cancellation")
        self.assertRedirects(self.client.post(url, data), url)
        placement.refresh_from_db()
        self.assertEqual(placement.end_date, self.day)

    def test_extension_cancellation_and_closed_request_rejection(self):
        assignment = self.reserve()
        detail = allocation_url("assignment-detail", assignment.pk)
        extension_url = allocation_url("extension-request", assignment.pk)
        self.client.force_login(self.student.user)
        self.assertContains(self.client.get(extension_url), 'type="date"')
        self.assertContains(self.client.post(extension_url, {
            "requested_check_in_deadline": self.day.isoformat(),
        }), "must be later")
        later = self.day + timedelta(days=2)
        self.assertRedirects(self.client.post(extension_url, {
            "requested_check_in_deadline": later.isoformat(), "reason": "Delayed journey",
        }), detail)
        self.assertEqual(self.client.get(extension_url).status_code, 409)
        extension = assignment.extensions.get()
        decision = allocation_url("extension-decide", assignment.pk, extension.pk)
        self.assertEqual(self.client.get(decision).status_code, 403)
        self.client.force_login(self.manager)
        self.assertRedirects(self.client.post(decision, {"approve": "approve"}), detail)
        assignment.refresh_from_db()
        self.assertEqual(assignment.check_in_deadline, later)
        self.assertEqual(assignment.expected_check_in, self.day)
        self.assertEqual(assignment.grace_period_days, 2)
        self.client.force_login(self.student.user)
        self.assertRedirects(self.client.post(extension_url, {
            "requested_check_in_deadline": (later + timedelta(days=1)).isoformat(),
        }), detail)
        cancel = allocation_url("reservation-cancel", assignment.pk)
        self.assertContains(self.client.post(cancel), "This field is required")
        self.assertRedirects(self.client.post(cancel, {"reason": "Private reason"}), detail)
        self.assertNotContains(self.client.get(detail), "Private reason")
        self.assertEqual(self.client.get(cancel).status_code, 409)
        self.assertTrue(self.room.available_beds.filter(pk=assignment.bed_id).exists())
        extension = assignment.extensions.get(status="PENDING")
        stale = allocation_url("extension-decide", assignment.pk, extension.pk)
        self.client.force_login(self.manager)
        self.assertNotContains(self.client.get(stale), 'value="approve"')
        self.assertContains(self.client.post(stale, {"approve": "approve"}), "can no longer be extended")
        self.assertRedirects(self.client.post(stale, {"approve": "reject"}), detail)

    def test_reservation_cancellation_releases_only_the_target_bed(self):
        reservation = self.reserve()
        other = make_student(
            "OTHERRES", self.building.campus, self.year, building=self.building, actor=self.admin,
        )
        unrelated = self.reserve(other)
        unrelated_state = Assignment.objects.values().get(pk=unrelated.pk)
        placement = self.student.current_campus_assignment
        campus_state = self.student.campus_assignments.values().get(pk=placement.pk)
        building_state = list(placement.building_placements.values())
        auth_fields = ("is_active", "is_claimed", "accountStatus", "session_version")
        account = User.objects.values(*auth_fields).get(pk=self.student.user_id)
        url = allocation_url("reservation-cancel", reservation.pk)
        detail = allocation_url("assignment-detail", reservation.pk)
        data = {"reason": "Fictional cancellation"}
        self.assertFalse(self.room.available_beds.filter(pk=reservation.bed_id).exists())

        self.client.force_login(other.user)
        self.assertIn(self.client.get(url).status_code, (403, 404))
        self.assertIn(self.client.post(url, data).status_code, (403, 404))
        reservation.refresh_from_db()
        self.assertEqual(reservation.status, Assignment.Status.RESERVED)

        self.client.force_login(self.manager)
        self.assertContains(self.client.get(url), "Cancel reservation")
        self.assertRedirects(self.client.post(url, data), detail)
        reservation.refresh_from_db()
        self.assertEqual(reservation.status, Assignment.Status.CANCELLED)
        self.assertEqual(reservation.cancelled_by_id, self.manager.pk)
        self.assertIsNotNone(reservation.cancelled_at)
        self.assertEqual(reservation.cancellation_reason, data["reason"])
        self.assertIsNotNone(reservation.allocation_member_id)
        self.assertTrue(self.room.available_beds.filter(pk=reservation.bed_id).exists())
        self.assertFalse(self.room.available_beds.filter(pk=unrelated.bed_id).exists())
        self.assertEqual(Assignment.objects.values().get(pk=unrelated.pk), unrelated_state)
        self.assertEqual(self.student.campus_assignments.values().get(pk=placement.pk), campus_state)
        self.assertEqual(list(placement.building_placements.values()), building_state)
        self.assertEqual(User.objects.values(*auth_fields).get(pk=self.student.user_id), account)

    def test_checkout_requires_confirmation_and_open_transfers_block_departure(self):
        source = self.occupied()
        detail = allocation_url("assignment-detail", source.pk)
        request = allocation_url("checkout-request", source.pk)
        self.client.force_login(self.student.user)
        self.assertRedirects(self.client.post(request, {
            "requested_checkout_date": self.day.isoformat(),
        }), detail)
        self.assertEqual(self.client.get(request).status_code, 409)
        checkout = source.checkout_requests.get()
        decide = allocation_url("checkout-decide", source.pk, checkout.pk)
        terminate = allocation_url("assignment-terminate", source.pk)
        self.client.force_login(self.staff)
        for url in (decide, terminate):
            self.assertEqual(self.client.get(url).status_code, 403)
            self.assertEqual(self.client.post(url).status_code, 403)
        self.client.force_login(self.manager)
        self.assertContains(self.client.post(decide, {"approve": "approve"}), "has departed")
        transfer = self.transfer(source)
        self.assertEqual(self.client.get(terminate).status_code, 409)
        self.assertContains(self.client.post(terminate, {
            "reason": "Departure", "departure_confirmed": "yes",
        }), "Resolve the open transfer")
        self.assertContains(self.client.post(decide, {
            "approve": "approve", "departure_confirmed": "yes",
        }), "Resolve the open transfer")
        with self.assertRaisesMessage(ConflictError, "Resolve the open transfer"):
            AssignmentService.resolve_checkout_request(
                actor=self.manager, checkout_request=checkout,
                approve=True, departure_confirmed=True,
            )
        self.assertRedirects(self.client.post(decide, {"approve": "reject"}), detail)
        source.refresh_from_db()
        self.assertEqual(source.status, Assignment.Status.CHECKED_IN)
        TransferService.reject_transfer(actor=self.manager, transfer_request=transfer)
        self.client.force_login(self.student.user)
        self.assertEqual(self.client.post(request, {
            "requested_checkout_date": self.day.isoformat(),
        }).status_code, 302)
        checkout = source.checkout_requests.get(status="PENDING")
        decide = allocation_url("checkout-decide", source.pk, checkout.pk)
        self.client.force_login(self.manager)
        self.assertRedirects(self.client.post(decide, {
            "approve": "approve", "departure_confirmed": "yes",
        }), detail)
        source.refresh_from_db()
        checkout.refresh_from_db()
        self.assertEqual(source.status, Assignment.Status.CHECKED_OUT)
        self.assertEqual(source.actual_check_out, checkout.departure_verified_at)
        self.assertEqual(self.client.get(decide).status_code, 409)

    def test_transfer_cancellation_views_and_reason_preservation(self):
        source = self.occupied()
        detail = allocation_url("assignment-detail", source.pk)
        request = allocation_url("transfer-request", source.pk)
        self.client.force_login(self.student.user)
        destination = self.destination(source)
        self.assertContains(self.client.get(request), destination.code)
        self.assertRedirects(self.client.post(request, {
            "destination_bed": destination.pk, "reason": "Room change",
            "requested_move_date": self.day.isoformat(),
        }), detail)
        transfer = source.transfer_requests.get()
        self.assertFalse(Assignment.objects.filter(transfer_request=transfer).exists())
        TransferService.approve_transfer(
            actor=self.manager, transfer_request=transfer, approved_move_date=self.day,
        )
        reservation = transfer.destination_assignment
        ask = allocation_url("transfer-cancellation-request", source.pk, transfer.pk)
        cancel = allocation_url("transfer-cancel", source.pk, transfer.pk)
        wrong_parent = allocation_url("transfer-cancellation-request", reservation.pk, transfer.pk)
        self.assertEqual(self.client.get(wrong_parent).status_code, 404)
        self.assertEqual(self.client.post(wrong_parent, {"reason": "Forged"}).status_code, 404)
        self.assertEqual(self.client.get(cancel).status_code, 403)
        self.assertEqual(self.client.post(cancel).status_code, 403)
        self.assertContains(self.client.get(ask), "Request transfer cancellation")
        self.assertRedirects(self.client.post(ask, {"reason": "Plans changed"}), detail)
        self.assertEqual(self.client.get(ask).status_code, 409)
        reservation.refresh_from_db()
        self.assertEqual(reservation.status, Assignment.Status.RESERVED)
        self.client.force_login(self.staff)
        self.assertEqual(self.client.get(ask).status_code, 403)
        self.assertEqual(self.client.post(ask, {"reason": "Forged"}).status_code, 403)
        self.assertContains(self.client.get(cancel), "Plans changed")
        self.assertRedirects(self.client.post(cancel, {"reason": "Overwrite"}), detail)
        self.assertEqual(self.client.get(cancel).status_code, 409)
        self.assertContains(self.client.post(cancel), "Only an open transfer")
        source.refresh_from_db()
        reservation.refresh_from_db()
        transfer.refresh_from_db()
        self.assertEqual(source.status, Assignment.Status.CHECKED_IN)
        self.assertEqual(reservation.status, Assignment.Status.CANCELLED)
        self.assertEqual(transfer.cancellation_reason, "Plans changed")
        self.assertEqual(reservation.cancellation_reason, "Plans changed")

    def test_manager_direct_transfer_requires_exact_review_and_keeps_source_occupied(self):
        source = self.occupied()
        destination = self.destination(source)
        url = allocation_url("transfer-request", source.pk)
        payload = {
            "destination_bed": destination.pk, "reason": "Approved relocation",
            "requested_move_date": self.day,
        }
        self.client.force_login(self.student.user)
        self.assertEqual(self.client.post(url, {**payload, "transfer_action": "review"}).status_code, 403)
        self.client.force_login(self.staff)
        self.assertEqual(self.client.post(url, {**payload, "transfer_action": "authorize"}).status_code, 403)
        self.assertFalse(TransferRequest.objects.exists())

        self.client.force_login(self.manager)
        review = self.client.post(url, {**payload, "transfer_action": "review"})
        self.assertContains(review, "The student already has institutional authorization")
        self.assertContains(review, "Step 2 of 2")
        self.assertFalse(TransferRequest.objects.exists())
        confirmation = {**payload, "transfer_action": "authorize", "direct_review": review.context["direct_review"]}
        self.assertContains(self.client.post(url, {**confirmation, "reason": "Tampered"}), "details changed")
        self.assertFalse(TransferRequest.objects.exists())
        self.assertRedirects(self.client.post(url, confirmation), allocation_url("assignment-detail", source.pk))
        transfer = TransferRequest.objects.get()
        self.assertEqual((transfer.status, transfer.initiated_by, transfer.decided_by),
                         (TransferRequest.Status.APPROVED, self.manager, self.manager))
        reservation = transfer.destination_assignment
        self.assertEqual((reservation.bed, reservation.status, reservation.grace_period_days),
                         (destination, Assignment.Status.RESERVED, source.grace_period_days))
        source.refresh_from_db()
        self.assertEqual(source.status, Assignment.Status.CHECKED_IN)
        self.client.post(url, confirmation)
        self.assertEqual(TransferRequest.objects.count(), 1)

    def test_direct_transfer_failed_reservation_rolls_back_the_request(self):
        source = self.reserve()
        destination = self.destination(source)
        options = dict(
            actor=self.manager, source_assignment=source, destination_bed=destination,
            reason="Approved relocation", requested_move_date=self.day,
        )
        with self.assertRaisesMessage(ConflictError, "checked-in source"):
            TransferService.authorize_transfer(**options)
        AssignmentService.check_in(actor=self.staff, assignment=source)
        with self.assertRaisesMessage(ValidationError, "other than the current bed"):
            TransferService.authorize_transfer(**{**options, "destination_bed": source.bed})
        with patch.object(Assignment, "save", side_effect=IntegrityError("Test reservation failure")):
            with self.assertRaisesMessage(ConflictError, "could not be reserved"):
                TransferService.authorize_transfer(**options)
        self.assertFalse(TransferRequest.objects.exists())
        self.assertEqual(Assignment.objects.count(), 1)
        source.refresh_from_db()
        self.assertEqual(source.status, Assignment.Status.CHECKED_IN)

    def test_cross_campus_direct_transfer_authorizes_placement_at_physical_completion(self):
        source = self.occupied()
        destination = self.transfer_target(cross_campus=True)
        initial = self.student.current_building_placement
        options = {
            "source_assignment": source, "destination_bed": destination,
            "reason": "Coordinated relocation", "requested_move_date": self.day,
            "authorize_placement": True, "placement_academic_year": self.year,
        }
        with self.assertRaises(PermissionDenied):
            TransferService.authorize_transfer(actor=self.manager, **options)
        with self.assertRaisesMessage(ValidationError, "Confirm institutional authorization"):
            TransferService.authorize_transfer(actor=self.admin, **{**options, "authorize_placement": False})
        self.assertFalse(TransferRequest.objects.exists())
        transfer = TransferService.authorize_transfer(actor=self.admin, **options)
        self.assertEqual(transfer.destination_assignment.bed, destination)
        self.assertEqual(self.student.current_building_placement, initial)
        self.assertEqual(self.student.campus_assignments.count(), 1)
        TransferService.complete_transfer(actor=self.admin, transfer_request=transfer, move_confirmed=True)
        self.assertEqual(self.student.current_building_placement.building, destination.building)
        self.assertEqual(self.student.campus_assignments.count(), 2)

    def test_transfer_completion_and_transfer_origin_guards(self):
        source = self.occupied()
        transfer = self.transfer(source)
        detail = allocation_url("assignment-detail", source.pk)
        self.client.force_login(self.manager)
        decide = allocation_url("transfer-decide", source.pk, transfer.pk)
        self.assertContains(self.client.get(decide), "Decide transfer")
        tomorrow = self.day + timedelta(days=1)
        self.assertRedirects(self.client.post(decide, {
            "approve": "approve", "approved_move_date": tomorrow.isoformat(),
        }), detail)
        destination = transfer.destination_assignment
        for name in ("assignment-check-in", "reservation-cancel"):
            url = allocation_url(name, destination.pk)
            self.assertEqual(self.client.get(url).status_code, 409)
            self.assertContains(self.client.post(url, {"reason": "Bypass", "arrival_confirmed": "on"}), "through its transfer")
        complete = allocation_url("transfer-complete", source.pk, transfer.pk)
        self.assertContains(self.client.get(complete), "Complete transfer")
        self.assertContains(self.client.post(complete, {"move_confirmed": "yes"}), "explicit approval")
        self.assertRedirects(self.client.post(complete, {
            "move_confirmed": "yes", "approve_early": "true",
        }), detail)
        source.refresh_from_db()
        destination.refresh_from_db()
        self.assertEqual(source.status, Assignment.Status.CHECKED_OUT)
        self.assertEqual(destination.status, Assignment.Status.CHECKED_IN)
        self.assertEqual(source.actual_check_out, destination.actual_check_in)
        self.client.force_login(self.student.user)
        self.assertContains(self.client.get(detail), "View destination assignment")
        self.assertContains(self.client.get(allocation_url("assignment-detail", destination.pk)),
                            "View source assignment")

    def test_deadline_command_uses_inclusive_campus_grace_and_is_repeatable(self):
        source = self.occupied()
        transfer = self.transfer(source)
        TransferService.approve_transfer(
            actor=self.manager, transfer_request=transfer, approved_move_date=self.day,
        )
        destination = transfer.destination_assignment
        TransferService.request_transfer_cancellation(
            actor=self.student.user, transfer_request=transfer, reason="Plans changed before expiry",
        )
        RoomService.create_room(actor=self.admin, floor=self.floor)
        student = make_student("NOSHOW", self.building.campus, self.year, building=self.building, actor=self.admin)
        ordinary = self.reserve(student)
        west = Campus.objects.create(
            university=self.building.campus.university, name="West Campus", code="WEST",
            country="LR", timezone="Africa/Monrovia",
        )
        west_building = Building.objects.create(
            campus=west, name="West Hall", code="WEST", building_number="12", max_floors=4,
            default_bed_configuration=self.building.default_bed_configuration,
            gender_policy=self.building.gender_policy,
            student_population=self.building.student_population,
            allocation_strategy=Building.AllocationStrategy.AUTOMATIC,
        )
        west_floor = Floor.objects.create(
            building=west_building, floor_number=1, max_rooms_per_floor=2,
        )
        RoomService.create_room(actor=self.admin, floor=west_floor)
        west_student = make_student("WESTSHOW", west, self.year, building=west_building, actor=self.admin)
        west_reservation = self.reserve(west_student, building=west_building)
        tz = ZoneInfo(self.building.campus.timezone)
        midnight = datetime.combine(self.day + timedelta(days=3), time.min, tz)
        west_midnight = datetime.combine(self.day + timedelta(days=3), time.min, ZoneInfo(west.timezone))
        for instant, counts in (
            (midnight - timedelta(seconds=1), "Marked overdue: 3. Expired: 0."),
            (midnight, "Marked overdue: 0. Expired: 2."),
            (midnight, "Marked overdue: 0. Expired: 0."),
            (west_midnight, "Marked overdue: 0. Expired: 1."),
        ):
            output = StringIO()
            with patch("django.utils.timezone.now", return_value=instant.astimezone(ZoneInfo("UTC"))):
                call_command("process_assignment_deadlines", stdout=output)
            self.assertIn(counts, output.getvalue())
        for record in (ordinary, destination, transfer, source, west_reservation):
            record.refresh_from_db()
        self.assertEqual(ordinary.status, Assignment.Status.EXPIRED)
        self.assertEqual(west_reservation.status, Assignment.Status.EXPIRED)
        self.assertEqual(west_reservation.expired_at, west_midnight)
        self.assertEqual(destination.status, Assignment.Status.EXPIRED)
        self.assertEqual(transfer.status, TransferRequest.Status.EXPIRED)
        self.assertEqual(transfer.cancellation_reason, "Plans changed before expiry")
        self.assertEqual(source.status, Assignment.Status.CHECKED_IN)

    def test_transfer_discovery_excludes_held_beds_and_forged_selections(self):
        source = self.occupied()
        destination = self.destination(source)
        other = make_student("HOLDOWNER", self.building.campus, self.year, building=self.building, actor=self.admin)
        now = timezone.now()
        period = BookingPeriod.objects.create(
            building=self.building, name="Test window",
            opens_at=now - timedelta(days=1), closes_at=now + timedelta(days=1),
        )
        booking = BookingRequest.objects.create(
            applicant=other, room=self.room, period=period,
            planned_check_in=self.day, expires_at=now + timedelta(hours=1),
        )
        participant = BookingParticipant.objects.create(booking=booking, student=other)
        self.client.force_login(self.student.user)
        url = allocation_url("transfer-request", source.pk)
        self.assertContains(self.client.get(url), destination.code)
        BookingHold.objects.create(participant=participant, bed=destination)
        response = self.client.get(url)
        self.assertNotContains(response, destination.code)
        self.assertContains(self.client.post(url, {
            "destination_bed": destination.pk, "reason": "Move",
            "requested_move_date": self.day.isoformat(),
        }), "still available and compatible")
        with self.assertRaisesMessage(ConflictError, "held for a booking"):
            self.transfer(source)
        self.assertFalse(TransferRequest.objects.exists())

    def test_transfer_rechecks_destination_gender_population_and_active_reservations(self):
        source = self.occupied()
        room = RoomService.create_room(actor=self.admin, floor=self.floor)
        destination = room.beds.get(position=1)
        url = allocation_url("transfer-request", source.pk)
        self.client.force_login(self.student.user)
        data = {
            "destination_bed": destination.pk, "reason": "Room change",
            "requested_move_date": self.day.isoformat(),
        }
        self.assertContains(self.client.get(url), destination.code)
        Floor.objects.filter(pk=self.floor.pk).update(
            gender_configuration=Floor.GenderConfiguration.FEMALE,
        )
        self.assertNotContains(self.client.get(url), destination.code)
        self.assertContains(self.client.post(url, data), "still available and compatible")
        Floor.objects.filter(pk=self.floor.pk).update(
            gender_configuration=Floor.GenderConfiguration.MIXED,
        )
        Building.objects.filter(pk=self.building.pk).update(
            student_population=Building.StudentPopulation.CHINESE,
        )
        self.assertNotContains(self.client.get(url), destination.code)
        Building.objects.filter(pk=self.building.pk).update(
            student_population=Building.StudentPopulation.INTERNATIONAL,
        )
        self.assertEqual(self.client.post(url, data).status_code, 302)
        transfer = source.transfer_requests.get()

        # Force the next ordinary allocation to use this exact bedroom position.
        Bed.objects.filter(pk=self.destination(source).pk).update(
            status=Bed.Status.MAINTENANCE,
        )
        other = make_student("STALEBED", self.building.campus, self.year, building=self.building, actor=self.admin)
        competing = self.reserve(other)
        self.assertEqual(competing.bed_id, destination.pk)
        with self.assertRaisesMessage(ConflictError, "already has an active assignment"):
            TransferService.approve_transfer(
                actor=self.manager, transfer_request=transfer, approved_move_date=self.day,
            )
        transfer.refresh_from_db()
        self.assertEqual(transfer.status, TransferRequest.Status.PENDING)
        self.assertFalse(Assignment.objects.filter(transfer_request=transfer).exists())

    def test_cross_campus_transfer_requires_real_placement_and_keeps_staff_scope(self):
        source = self.occupied()
        campus = Campus.objects.create(
            university=self.building.campus.university, name="West Campus", code="WEST",
            country="LR", timezone="Africa/Monrovia",
        )
        building = Building.objects.create(
            campus=campus, name="West Hall", code="WEST", building_number="12", max_floors=4,
            default_bed_configuration=self.building.default_bed_configuration,
            gender_policy=self.building.gender_policy,
            student_population=self.building.student_population,
        )
        floor = Floor.objects.create(building=building, floor_number=1, max_rooms_per_floor=4)
        room = RoomService.create_room(actor=self.admin, floor=floor)
        destination = room.beds.get(position=1)
        move_day = timezone.localdate(timezone=ZoneInfo(campus.timezone))
        options = {
            "source_assignment": source, "destination_bed": destination,
            "reason": "New campus", "requested_move_date": move_day,
        }
        for actor in (self.student.user, self.staff):
            with self.assertRaises(PermissionDenied):
                TransferService.request_transfer(actor=actor, **options)
        with self.assertRaisesMessage(ValidationError, "Confirm institutional authorization"):
            TransferService.request_transfer(actor=self.admin, **options)

        from apps.profiles.student.services.building_placement_service import BuildingPlacementService
        BuildingPlacementService.end(actor=self.admin, student=self.student,
                                    placement_id=self.student.current_building_placement.pk,
                                    end_date=move_day, reason="Authorize campus change")
        placement = CampusAssignmentService.transfer_student(
            actor=self.admin, student=self.student, new_campus=campus,
            academic_year=self.year, start_date=move_day,
        )
        BuildingPlacementService.authorize(actor=self.admin, student=self.student, building=building,
                                          start_date=move_day, reason="Destination housing approved")
        source.refresh_from_db()
        self.assertEqual(source.status, Assignment.Status.CHECKED_IN)
        transfer = TransferService.request_transfer(actor=self.admin, **options)
        TransferService.approve_transfer(
            actor=self.admin, transfer_request=transfer, approved_move_date=move_day,
        )
        destination_detail = allocation_url("assignment-detail", transfer.destination_assignment.pk)
        source_detail = allocation_url("assignment-detail", source.pk)
        cancel = allocation_url("transfer-cancel", source.pk, transfer.pk)
        ask = allocation_url("transfer-cancellation-request", source.pk, transfer.pk)
        self.client.force_login(self.student.user)
        self.assertContains(self.client.get(source_detail), "West Hall")
        self.assertContains(self.client.get(source_detail), destination_detail)
        self.assertEqual(self.client.get(ask).status_code, 403)
        self.client.force_login(self.staff)
        self.assertNotContains(self.client.get(source_detail), "West Hall")
        directory = allocation_url("assignment-list")
        self.assertNotContains(self.client.get(directory, {"work": "transfers"}), "West Hall")
        self.client.force_login(self.admin)
        self.assertContains(self.client.get(directory, {"work": "transfers"}), "Cross-campus")
        self.assertContains(self.client.get(directory, {"work": "transfers"}), "West Hall")
        self.client.force_login(self.staff)
        self.assertEqual(self.client.get(cancel).status_code, 403)
        self.assertEqual(self.client.post(cancel, {"reason": "Outside scope"}).status_code, 403)
        self.assertEqual(self.client.get(destination_detail).status_code, 404)
        TransferService.complete_transfer(
            actor=self.admin, transfer_request=transfer, move_confirmed=True,
        )
        placement.refresh_from_db()
        self.assertEqual(placement.campus, campus)
        transfer.refresh_from_db()
        self.assertEqual(transfer.status, TransferRequest.Status.COMPLETED)

    def test_coordinated_same_campus_move_changes_placement_only_at_completion(self):
        source = self.occupied()
        initial = self.student.current_building_placement
        destination = self.transfer_target()
        url = allocation_url("transfer-request", source.pk)
        self.client.force_login(self.staff)
        self.assertNotContains(self.client.get(url), "Move Hall")
        self.assertContains(self.client.post(url, {
            "destination_bed": destination.pk, "reason": "Foreign move", "requested_move_date": self.day,
            "authorize_placement": "on", "placement_academic_year": self.year.pk,
        }), "still available and compatible")
        self.client.force_login(self.admin)
        self.assertContains(self.client.get(url), "Move Hall")
        response = self.client.post(url, {
            "destination_bed": destination.pk, "reason": "Move authorized", "requested_move_date": self.day,
            "authorize_placement": "on",
        })
        self.assertEqual(response.status_code, 302)
        transfer = source.transfer_requests.get()
        self.assertIsNone(transfer.placement_academic_year_id)
        approvable = allocation_url("transfer-decide", source.pk, transfer.pk)
        self.assertContains(self.client.get(approvable), "Institutional authorization will change")
        approved = self.client.post(approvable, {"approve": "approve", "approved_move_date": self.day})
        self.assertEqual(approved.status_code, 302)
        reservation = Assignment.objects.get(transfer_request=transfer)
        self.assertEqual(reservation.bed_id, destination.pk)
        self.assertEqual(reservation.status, Assignment.Status.RESERVED)
        source.refresh_from_db()
        self.assertEqual(source.status, Assignment.Status.CHECKED_IN)
        self.assertEqual(self.student.current_building_placement.pk, initial.pk)
        self.assertEqual(self.client.post(
            allocation_url("transfer-complete", source.pk, transfer.pk), {"move_confirmed": "yes"},
        ).status_code, 302)
        source.refresh_from_db()
        reservation.refresh_from_db()
        initial.refresh_from_db()
        target = self.student.current_building_placement
        self.assertEqual(source.status, Assignment.Status.CHECKED_OUT)
        self.assertEqual(reservation.status, Assignment.Status.CHECKED_IN)
        self.assertEqual(source.actual_check_out, reservation.actual_check_in)
        self.assertEqual(target.campus_placement_id, initial.campus_placement_id)
        self.assertEqual(target.building_id, destination.room.floor.building_id)
        self.assertEqual(target.start_date, initial.end_date)
        self.assertEqual(target.start_date, self.day)

    def test_cross_campus_move_preserves_history_and_rolls_back_failed_arrival(self):
        source = self.occupied()
        old = self.student.current_building_placement
        campus_placement = old.campus_placement
        destination = self.transfer_target(cross_campus=True)
        transfer = self.coordinated(source, destination)
        TransferService.approve_transfer(actor=self.admin, transfer_request=transfer, approved_move_date=self.day)
        reservation = Assignment.objects.get(transfer_request=transfer)
        save = AssignmentService._save_assignment

        def fail_destination(assignment, *, fields):
            if assignment.pk == reservation.pk:
                raise ConflictError("Synthetic arrival failure")
            return save(assignment, fields=fields)

        with patch.object(AssignmentService, "_save_assignment", side_effect=fail_destination):
            with self.assertRaisesMessage(ConflictError, "Synthetic arrival failure"):
                TransferService.complete_transfer(actor=self.admin, transfer_request=transfer, move_confirmed=True)
        source.refresh_from_db()
        reservation.refresh_from_db()
        self.assertEqual(source.status, Assignment.Status.CHECKED_IN)
        self.assertEqual(reservation.status, Assignment.Status.RESERVED)
        self.assertEqual(self.student.current_building_placement.pk, old.pk)
        self.assertEqual(self.student.campus_assignments.count(), 1)
        self.assertFalse(AuditRecord.objects.filter(event="transfer.completed", reference=str(transfer.pk)).exists())

        TransferService.complete_transfer(actor=self.admin, transfer_request=transfer, move_confirmed=True)
        campus_placement.refresh_from_db()
        old.refresh_from_db()
        target = self.student.current_building_placement
        self.assertEqual(campus_placement.status, StudentAssignCampus.AssignmentStatus.TRANSFERRED)
        self.assertEqual(campus_placement.end_date, old.end_date)
        self.assertEqual(target.start_date, old.end_date)
        self.assertEqual(target.campus_placement.start_date, target.start_date)
        self.assertEqual(target.campus_placement.academic_year, self.year)
        self.assertEqual(target.building_id, destination.room.floor.building_id)
        self.assertIsNone(target.campus_placement.campus_arrival_date)

    def test_unclassified_cross_campus_move_preserves_original_year_and_completes(self):
        source = self.occupied()
        old = self.student.current_campus_assignment
        destination = self.transfer_target(cross_campus=True)
        self.assertIsNone(self.student.current_enrollment)
        transfer = TransferService.request_transfer(
            actor=self.admin, source_assignment=source, destination_bed=destination,
            reason="Verified move", requested_move_date=self.day, authorize_placement=True,
        )
        self.assertIsNone(transfer.placement_plan["academic_year"])
        TransferService.approve_transfer(actor=self.admin, transfer_request=transfer, approved_move_date=self.day)
        source.refresh_from_db()
        self.assertEqual(source.status, Assignment.Status.CHECKED_IN)
        self.assertEqual(self.student.current_campus_assignment, old)
        TransferService.complete_transfer(actor=self.admin, transfer_request=transfer, move_confirmed=True)
        new = self.student.current_campus_assignment
        old.refresh_from_db()
        self.assertEqual(old.academic_year_id, self.year.pk)
        self.assertEqual(old.end_date, new.start_date)
        self.assertIsNone(new.academic_year_id)
        self.assertEqual(new.campus_id, destination.room.floor.building.campus_id)
        self.assertEqual(Assignment.objects.get(transfer_request=transfer).status, Assignment.Status.CHECKED_IN)

    def test_coordinated_cancel_after_stale_placement_preserves_source(self):
        source = self.occupied()
        placement = self.student.current_building_placement
        transfer = self.coordinated(source, self.transfer_target())
        TransferService.approve_transfer(actor=self.admin, transfer_request=transfer, approved_move_date=self.day)
        placement.reason = "Institutional evidence corrected"
        placement.save(update_fields=["reason", "updated_at"])
        with self.assertRaisesMessage(ConflictError, "reviewed placement or destination changed"):
            TransferService.complete_transfer(actor=self.admin, transfer_request=transfer, move_confirmed=True)
        TransferService.cancel_transfer(actor=self.admin, transfer_request=transfer, reason="Review current records")
        source.refresh_from_db()
        self.assertEqual(source.status, Assignment.Status.CHECKED_IN)
        self.assertEqual(self.student.current_building_placement.reason, "Institutional evidence corrected")
        self.assertEqual(Assignment.objects.get(transfer_request=transfer).status, Assignment.Status.CANCELLED)

    def test_coordinated_expiry_releases_only_destination_and_repeats_safely(self):
        source = self.occupied()
        old = self.student.current_building_placement
        transfer = self.coordinated(source, self.transfer_target(cross_campus=True))
        TransferService.approve_transfer(actor=self.admin, transfer_request=transfer, approved_move_date=self.day)
        end = datetime.combine(self.day + timedelta(days=3), time.min, ZoneInfo(self.building.campus.timezone))
        with patch("django.utils.timezone.now", return_value=end):
            self.assertEqual(TransferService.process_transfer_deadline(transfer_id=transfer.pk), "expired")
            self.assertIsNone(TransferService.process_transfer_deadline(transfer_id=transfer.pk))
        self.assertEqual(Assignment.objects.get(transfer_request=transfer).status, Assignment.Status.EXPIRED)
        self.assertEqual(Assignment.objects.get(pk=source.pk).status, Assignment.Status.CHECKED_IN)
        self.assertEqual(self.student.current_building_placement.pk, old.pk)
        self.assertEqual(self.student.campus_assignments.count(), 1)
        audit = AuditRecord.objects.get(event="transfer.reservation_expired", reference=str(transfer.pk))
        self.assertEqual(audit.actor_role, "SYSTEM")
        self.assertEqual(audit.actor_reference, "")

    def test_same_day_source_interval_cannot_be_rewritten_for_a_move(self):
        source = self.occupied()
        placement = self.student.current_building_placement
        placement.start_date = self.day
        placement.save(update_fields=["start_date", "updated_at"])
        with self.assertRaisesMessage(ConflictError, "cannot end on its start date"):
            self.coordinated(source, self.transfer_target())
        self.assertFalse(source.transfer_requests.exists())
        self.assertEqual(placement.pk, self.student.current_building_placement.pk)

    def test_coordinated_cross_campus_waits_when_local_dates_differ(self):
        source = self.occupied()
        original = self.student.current_building_placement
        destination = self.transfer_target(cross_campus=True, timezone_name="America/Los_Angeles")
        instant = datetime.combine(self.day, time(17, 0), ZoneInfo("UTC"))
        move_day = instant.astimezone(ZoneInfo("America/Los_Angeles")).date()
        with patch("django.utils.timezone.now", return_value=instant):
            transfer = TransferService.request_transfer(
                actor=self.admin, source_assignment=source, destination_bed=destination,
                reason="Move verified", requested_move_date=move_day, authorize_placement=True,
                placement_academic_year=self.year,
            )
            TransferService.approve_transfer(actor=self.admin, transfer_request=transfer, approved_move_date=move_day)
            with self.assertRaisesMessage(ConflictError, "different calendar dates"):
                TransferService.complete_transfer(actor=self.admin, transfer_request=transfer, move_confirmed=True)
        self.assertEqual(self.student.current_building_placement.pk, original.pk)
        self.assertEqual(Assignment.objects.get(pk=source.pk).status, Assignment.Status.CHECKED_IN)
        self.assertEqual(Assignment.objects.get(transfer_request=transfer).status, Assignment.Status.RESERVED)

    def test_profile_change_flags_review_and_termination_preserves_history(self):
        assignment = self.occupied()
        StudentService.set_eligibility(
            actor=self.admin, student=self.student,
            eligibility_status=Student.EligibilityStatus.INELIGIBLE,
        )
        assignment.refresh_from_db()
        self.assertEqual(assignment.review_status, Assignment.ReviewStatus.PENDING)
        self.assertEqual(assignment.status, Assignment.Status.CHECKED_IN)
        self.client.force_login(self.manager)
        detail = allocation_url("assignment-detail", assignment.pk)
        directory = allocation_url("assignment-list")
        self.assertContains(self.client.get(directory, {"work": "eligibility"}), detail)
        self.assertEqual(self.client.post(
            allocation_url("eligibility-decide", assignment.pk), {"approve": "reject"},
        ).status_code, 302)
        self.assertNotContains(self.client.get(directory, {"work": "eligibility"}), detail)
        terminate = allocation_url("assignment-terminate", assignment.pk)
        self.assertContains(self.client.post(terminate, {"reason": "Administrative departure"}),
                            "This field is required")
        self.assertRedirects(self.client.post(terminate, {
            "reason": "Administrative departure", "departure_confirmed": "yes",
        }), detail)
        assignment.refresh_from_db()
        self.assertEqual(assignment.status, Assignment.Status.TERMINATED)
        self.assertEqual(assignment.review_status, Assignment.ReviewStatus.REJECTED)
        self.assertEqual(assignment.terminated_by, self.manager)
        self.client.force_login(self.student.user)
        self.assertContains(self.client.get(directory, {"scope": "all"}), detail)
        self.assertNotContains(self.client.get(detail), "Administrative departure")


class HousingLifecycleContentionTests(LifecycleFixtures, TransactionTestCase):
    def setUp(self):
        self.assertEqual(connection.vendor, "postgresql")
        self.make_lifecycle_fixtures()

    def race(self, *operations):
        barrier = Barrier(len(operations), timeout=5)

        def run(operation):
            try:
                with connections["default"].cursor() as cursor:
                    cursor.execute("SET lock_timeout = '5s'")
                    cursor.execute("SET statement_timeout = '10s'")
                barrier.wait()
                return operation()
            except ConflictError:
                return "conflict"
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=len(operations)) as pool:
            attempts = [pool.submit(run, operation) for operation in operations]
            return [attempt.result(timeout=20) for attempt in attempts]

    def test_check_in_holds_staff_account_authority_until_commit(self):
        reservation = self.reserve()

        def suspend_account():
            try:
                with transaction.atomic(), connection.cursor() as cursor:
                    cursor.execute("SET LOCAL lock_timeout = '500ms'")
                    User.objects.filter(pk=self.staff.pk).update(
                        accountStatus=User.AccountStatus.SUSPENDED, is_active=False,
                    )
            finally:
                connection.close()

        with transaction.atomic():
            AssignmentService.check_in(actor=self.staff, assignment=reservation)
            with ThreadPoolExecutor(max_workers=1) as worker:
                with self.assertRaises(OperationalError) as blocked:
                    worker.submit(suspend_account).result(timeout=5)
            self.assertEqual(blocked.exception.__cause__.sqlstate, "55P03")
        suspend_account()
        reservation.refresh_from_db()
        self.assertEqual(reservation.status, Assignment.Status.CHECKED_IN)

    def test_termination_rejects_in_progress_and_committed_manager_demotion(self):
        assignment = self.occupied()
        manager_profile = self.manager.staff_profile

        def terminate():
            return AssignmentService.terminate_assignment(
                actor=self.manager, assignment=assignment,
                reason="Resident departed", departure_confirmed=True,
            )

        with transaction.atomic():
            Staff.objects.filter(pk=manager_profile.pk).update(role=Staff.Role.BUILDING_STAFF)
            self.assertEqual(self.race(terminate), ["conflict"])
        with self.assertRaises(PermissionDenied):
            terminate()
        assignment.refresh_from_db()
        self.assertEqual(assignment.status, Assignment.Status.CHECKED_IN)

    def test_transfer_approval_and_allocation_contend_for_exact_destination(self):
        source = self.occupied()
        transfer = self.transfer(source)
        other = make_student("LIFERACE", self.building.campus, self.year, building=self.building, actor=self.admin)
        transfers, allocation = self.race(
            lambda: TransferService.approve_transfer(
                actor=self.manager, transfer_request=transfer, approved_move_date=self.day,
            ),
            lambda: self.reserve(other),
        )
        self.assertEqual([transfers, allocation].count("conflict"), 1)
        active = Assignment.objects.get(
            bed=transfer.destination_bed, status=Assignment.Status.RESERVED,
        )
        if transfers == "conflict":
            self.assertEqual(active.student, other)
        else:
            self.assertEqual(active.transfer_request, transfer)
        source.refresh_from_db()
        self.assertEqual(source.status, Assignment.Status.CHECKED_IN)

    def test_competing_direct_transfers_reserve_the_exact_bed_once(self):
        first = self.occupied()
        second_student = make_student("LIFERACE", self.building.campus, self.year,
                                      building=self.building, actor=self.admin)
        second = AssignmentService.check_in(actor=self.staff, assignment=self.reserve(second_student))
        destination = RoomService.create_room(actor=self.admin, floor=self.floor).beds.first()

        def authorize(source):
            return TransferService.authorize_transfer(
                actor=self.manager, source_assignment=source, destination_bed=destination,
                reason="Room relocation", requested_move_date=self.day,
            )

        results = self.race(lambda: authorize(first), lambda: authorize(second))
        self.assertEqual(results.count("conflict"), 1)
        transfer = TransferRequest.objects.get()
        self.assertEqual(transfer.destination_assignment.bed, destination)
        self.assertEqual(Assignment.objects.filter(id__in=[first.pk, second.pk], status="CHECKED_IN").count(), 2)

    def test_coordinated_completion_and_cancellation_serialize_with_placement_change(self):
        from apps.profiles.student.services.building_placement_service import BuildingPlacementService

        source = self.occupied()
        placement = self.student.current_building_placement
        transfer = self.coordinated(source, self.transfer_target(cross_campus=True))
        TransferService.approve_transfer(actor=self.admin, transfer_request=transfer, approved_move_date=self.day)
        complete, cancel, end = self.race(
            lambda: TransferService.complete_transfer(actor=self.admin, transfer_request=transfer, move_confirmed=True),
            lambda: TransferService.cancel_transfer(actor=self.admin, transfer_request=transfer, reason="Move cancelled"),
            lambda: BuildingPlacementService.end(
                actor=self.admin, student=self.student, placement_id=placement.pk,
                end_date=self.day, reason="Independent institutional decision",
            ),
        )
        transfer.refresh_from_db()
        source.refresh_from_db()
        reservation = Assignment.objects.get(transfer_request=transfer)
        if complete == "conflict":
            self.assertNotEqual(cancel, "conflict")
            self.assertEqual(reservation.status, Assignment.Status.CANCELLED)
            self.assertEqual(source.status, Assignment.Status.CHECKED_IN)
            self.assertFalse(self.student.campus_assignments.exclude(campus=self.building.campus).exists())
        else:
            self.assertEqual((cancel, end), ("conflict", "conflict"))
            self.assertEqual(reservation.status, Assignment.Status.CHECKED_IN)
            self.assertEqual(source.status, Assignment.Status.CHECKED_OUT)
            self.assertEqual(self.student.campus_assignments.count(), 2)

    def test_check_in_and_expiration_serialize_at_the_campus_cutoff(self):
        reservation = self.reserve(grace=0)
        tz = ZoneInfo(self.building.campus.timezone)
        midnight = datetime.combine(self.day + timedelta(days=1), time.min, tz)
        clock = local()
        real_now = timezone.now

        def check_in():
            clock.instant = midnight - timedelta(seconds=1)
            return AssignmentService.check_in(actor=self.staff, assignment=reservation)

        def expire():
            clock.instant = midnight
            return AssignmentService.process_reservation_deadline(assignment_id=reservation.pk)

        with patch("django.utils.timezone.now", side_effect=lambda: getattr(clock, "instant", real_now())):
            arrival, deadline = self.race(check_in, expire)
        reservation.refresh_from_db()
        if arrival == "conflict":
            self.assertEqual(deadline, "expired")
            self.assertEqual(reservation.status, Assignment.Status.EXPIRED)
            self.assertIsNone(reservation.actual_check_in)
        else:
            self.assertIsNone(deadline)
            self.assertEqual(reservation.status, Assignment.Status.CHECKED_IN)
            self.assertIsNone(reservation.expired_at)


class CoordinatedTransferMigrationTests(LifecycleFixtures, TransactionTestCase):
    def test_profiles_rollback_keeps_transfer_schema_and_legacy_transfer_replays(self):
        self.make_lifecycle_fixtures()
        transfer = self.transfer(self.occupied())
        old = ("assignments", "0003_allow_transfer_cancellation_request_reason")
        coordinated = ("assignments", "0004_coordinated_transfer_placement")
        current = ("assignments", "0005_transfer_batch")
        executor = MigrationExecutor(connection)
        rollback = executor.migration_plan([("profiles", "0013_link_historical_decisions")])
        affected = {(entry.app_label, entry.name) for entry, _ in rollback}
        self.assertNotIn(coordinated, affected)
        self.assertNotIn(current, affected)

        with transaction.atomic():
            MigrationExecutor(connection).migrate([old])
            MigrationExecutor(connection).migrate([current])
            transfer.refresh_from_db()
            self.assertIsNone(transfer.batch_id)
            self.assertEqual(transfer.placement_plan, {})
            self.assertIsNone(transfer.placement_academic_year_id)
            self.assertEqual(transfer.transfer_reason, "A quieter location")
            self.assertEqual(transfer.status, TransferRequest.Status.PENDING)
            self.assertFalse(Assignment.objects.filter(transfer_request=transfer).exists())
            transaction.set_rollback(True)

class FreshHousingLifecycleTests(TestCase):
    def test_provision_claim_book_arrive_and_checkout_without_academic_placement_data(self):
        from apps.bookings.services.booking_period_service import create_booking_period
        from apps.profiles.provisioning.service import IdentityProvisioningService

        admin = User.objects.create_superuser(email="fresh-housing@example.test", password="FixturesOnly-Admin!")
        floor = make_hierarchy()
        building = floor.building
        campus = building.campus
        room = RoomService.create_room(actor=admin, floor=floor)
        bed = room.beds.get(position=2)
        year = make_year(building)
        day = timezone.localdate(timezone=ZoneInfo(campus.timezone))
        dob = date(2003, 4, 8)
        provisioned = IdentityProvisioningService.provision_student(
            actor=admin, student_id="0000000119", first_name="Fictional", last_name="Arrival",
            gender=Gender.objects.get(code="M"), nationality="LR", date_of_birth=dob,
            eligibility_status=Student.EligibilityStatus.ELIGIBLE,
            campus=campus, building=building, placement_start_date=day,
            placement_reason="Verified housing authorization",
        )
        student = provisioned.profile
        placement = student.campus_assignments.get()
        self.assertIsNone(placement.academic_year_id)
        self.assertIsNone(student.current_enrollment)
        self.assertFalse(Assignment.objects.exists())
        self.assertFalse(BookingRequest.objects.exists())
        self.assertFalse(provisioned.account.is_claimed)
        password = "Self-Set-Housing-Password-712!"
        steps = (
            ("verify-credentials", {"identifier": student.student_id, "temp_password": provisioned.temporary_password}, "verify-dob"),
            ("verify-dob", {"date_of_birth": dob.isoformat()}, "update-password"),
            ("update-password", {"new_password": password, "confirm_password": password}, "login"),
            ("login", {"identifier": student.student_id, "password": password}, "dashboard"),
        )
        for step, payload, next_step in steps:
            response = self.client.post(reverse(f"accounts:{step}"), payload)
            self.assertRedirects(response, reverse(f"accounts:{next_step}"), fetch_redirect_response=False)

        now = timezone.now()
        period = create_booking_period(
            actor=admin, building_id=building.pk, name="First housing intake", academic_year=year,
            opens_at=now - timedelta(hours=1), closes_at=now + timedelta(hours=1),
        )
        create = reverse("bookings:student_booking_create")
        selection = {
            "room_id": room.pk, "period_id": period.pk, "planned_check_in": day,
            f"bed_{student.pk}": bed.pk,
        }
        review = self.client.post(create, {**selection, "review_selection": "1"})
        self.assertContains(review, "Review booking")
        self.assertFalse(BookingHold.objects.exists())
        response = self.client.post(create, {**selection, "selection_token": review.context["selection_token"]})
        self.assertEqual(response.status_code, 302)
        booking = BookingRequest.objects.get()
        self.assertEqual(BookingHold.objects.get(participant__booking=booking).bed_id, bed.pk)

        manager = make_staff("FRESHMGR", building, Staff.Role.BUILDING_MANAGER)
        staff = make_staff("FRESHWORK", building, Staff.Role.BUILDING_STAFF)
        BookingService.approve_solo(actor=manager, booking_id=booking.pk, check_in_deadline=day)
        reservation = Assignment.objects.get()
        self.assertEqual(reservation.bed_id, bed.pk)
        self.assertEqual(reservation.allocation_member.allocation_request.booking_request_id, booking.pk)
        self.assertEqual(reservation.status, Assignment.Status.RESERVED)
        self.assertFalse(BookingHold.objects.filter(closed_at__isnull=True).exists())
        staff_client = Client()
        staff_client.force_login(staff)
        detail = allocation_url("assignment-detail", reservation.pk)
        self.assertRedirects(staff_client.post(allocation_url("assignment-check-in", reservation.pk), {"arrival_confirmed": "on"}), detail)
        self.assertRedirects(self.client.post(allocation_url("checkout-request", reservation.pk), {
            "requested_checkout_date": day, "reason": "Departure",
        }), detail)
        checkout = reservation.checkout_requests.get()
        manager_client = Client()
        manager_client.force_login(manager)
        self.assertRedirects(manager_client.post(allocation_url("checkout-decide", reservation.pk, checkout.pk), {
            "approve": "approve", "departure_confirmed": "yes",
        }), detail)
        reservation.refresh_from_db()
        self.assertEqual(reservation.status, Assignment.Status.CHECKED_OUT)
        self.assertTrue(room.available_beds.filter(pk=bed.pk).exists())
        self.assertEqual(student.current_building_placement.campus_placement_id, placement.pk)
