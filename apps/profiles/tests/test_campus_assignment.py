from datetime import date, datetime, timedelta, timezone as datetime_timezone
from unittest.mock import patch

from django.contrib.auth.models import AnonymousUser
from django.core.exceptions import PermissionDenied as HttpPermissionDenied
from django.test import RequestFactory, SimpleTestCase, TestCase, override_settings
from django.urls import include, path, resolve, reverse
from django.utils import timezone

from apps.accounts.models import User
from apps.accommodations.models import Campus
from apps.core.exceptions import ConflictError, PermissionDenied, ValidationError
from apps.profiles.student.forms.campus_assignment_forms import (
    AssignStudentCampusForm,
    CampusTransferDetailsForm,
    RecordCampusArrivalForm,
)
from apps.profiles.student.models.academic_year import AcademicYear
from apps.profiles.student.models.campus_assignment import StudentAssignCampus
from apps.profiles.student.models.student_models import Student
from apps.profiles.student.services.campus_assignment_service import CampusAssignmentService
from apps.profiles.views.student.campus_assignment_views import (
    CampusAssignmentListView,
    CampusAssignmentReadMixin,
)
from apps.profiles.student.services.academic_year_service import (
    AcademicYearService,
)

urlpatterns = [path("profiles/", include("apps.profiles.urls"))]


def account(account_type: User.AccountType) -> User:
    """Return an unsaved actor using the configured account model."""
    return User(
        account_type=account_type,
        accountStatus=User.AccountStatus.ACTIVE,
        is_active=True,
    )


@override_settings(USE_TZ=True, TIME_ZONE="Asia/Shanghai")
class CampusArrivalFormTests(SimpleTestCase):
    def test_actual_arrival_requires_a_time(self) -> None:
        form = RecordCampusArrivalForm({"campus_arrival_date": "2025-04-03"})

        self.assertFalse(form.is_valid())
        self.assertIn("campus_arrival_date", form.errors)

    def test_arrival_uses_the_current_timezone_and_preserves_seconds(self) -> None:
        with timezone.override("Asia/Shanghai"):
            form = RecordCampusArrivalForm({"campus_arrival_date": "2025-04-03T09:15:29"})
            self.assertTrue(form.is_valid(), form.errors)

        timestamp = form.cleaned_data["campus_arrival_date"]
        self.assertEqual(timestamp.utcoffset(), timedelta(hours=8))
        self.assertEqual((timestamp.hour, timestamp.minute, timestamp.second), (9, 15, 29))

    def test_assignment_and_transfer_allow_an_unknown_arrival(self) -> None:
        for form_class in (AssignStudentCampusForm, CampusTransferDetailsForm):
            with self.subTest(form=form_class.__name__):
                field = form_class.base_fields["campus_arrival_date"]
                self.assertFalse(field.required)
                self.assertIsNone(field.clean(""))

    def test_arrival_form_rejects_a_future_timestamp(self) -> None:
        timestamp = timezone.now() + timedelta(days=1)
        form = RecordCampusArrivalForm({"campus_arrival_date": timestamp.isoformat()})

        self.assertFalse(form.is_valid())
        self.assertIn("campus_arrival_date", form.errors)

    @override_settings(USE_TZ=False)
    def test_arrival_form_handles_explicit_offset_when_timezones_are_disabled(self) -> None:
        form = RecordCampusArrivalForm({"campus_arrival_date": "2025-04-03T09:15:29+08:00"})

        self.assertFalse(form.is_valid())
        self.assertIn("campus_arrival_date", form.errors)


@override_settings(ROOT_URLCONF=__name__, LOGIN_URL="/accounts/login/", USE_TZ=True)
class CampusAssignmentViewTests(SimpleTestCase):
    def setUp(self) -> None:
        self.factory = RequestFactory()

    def test_anonymous_list_redirects_to_login(self) -> None:
        url = reverse("profiles:campus-assignment-list")
        request = self.factory.get(url)
        request.user = AnonymousUser()

        response = resolve(url).func(request)

        self.assertRedirects(
            response,
            f"/accounts/login/?next={url}",
            fetch_redirect_response=False,
        )

    def test_student_reads_are_filtered_to_their_account(self) -> None:
        request = self.factory.get(
            reverse("profiles:campus-assignment-list"),
        )

        request.user = account(User.AccountType.STUDENT)

        view = CampusAssignmentListView()
        view.setup(request)

        # Test the ownership scope independently of the directory's
        # database-backed search and filter validation.
        with patch.object(
            StudentAssignCampus.objects,
            "select_related",
        ) as select_related:
            CampusAssignmentReadMixin.get_queryset(view)

        select_related.return_value.filter.assert_called_once_with(
            student__user_id=request.user.pk,
        )
        
    def test_student_cannot_record_arrival(self) -> None:
        url = reverse("profiles:campus-assignment-arrival", args=[1])
        request = self.factory.post(url, {"campus_arrival_date": "2025-04-03T09:15:29"})
        request.user = account(User.AccountType.STUDENT)

        with self.assertRaises(HttpPermissionDenied):
            resolve(url).func(request, pk=1)

    def test_admin_arrival_post_passes_target_and_timestamp(
        self,
    ) -> None:
        url = reverse(
            "profiles:campus-assignment-arrival",
            args=[1],
        )

        version = datetime(
            2025, 4, 3, 1, 0, 0,
            tzinfo=datetime_timezone.utc,
        )

        request = self.factory.post(
            url,
            {
                "campus_arrival_date": "2025-04-03T09:15:29",
                "expected_updated_at": version.isoformat(),
                "expected_campus_timezone": "Asia/Shanghai",
            },
        )

        request.user = account(
            User.AccountType.ADMIN,
        )

        assignment = StudentAssignCampus(
            pk=1,
            campus=Campus(
                pk=1,
                timezone="Asia/Shanghai",
            ),
            updated_at=version,
        )

        view_module = (
            "apps.profiles.views.student.campus_assignment_views"
        )

        with (
            patch(
                f"{view_module}.get_object_or_404",
                return_value=assignment,
            ),

            patch.object(
                CampusAssignmentService,
                "record_arrival",
                return_value=assignment,
            ) as record,

            patch(f"{view_module}.messages.success"),
        ):
            response = resolve(url).func(
                request,
                pk=1,
            )

        arguments = record.call_args.kwargs

        self.assertEqual(
            arguments["actor"],
            request.user,
        )

        self.assertEqual(
            arguments["assignment"],
            assignment,
        )

        self.assertEqual(
            arguments["expected_updated_at"],
            version,
        )

        self.assertEqual(
            arguments["expected_campus_timezone"],
            "Asia/Shanghai",
        )

        self.assertEqual(
            arguments["campus_arrival_date"].astimezone(
                datetime_timezone.utc,
            ),
            datetime(
                2025, 4, 3, 1, 15, 29,
                tzinfo=datetime_timezone.utc,
            ),
        )

        self.assertRedirects(
            response,
            reverse(
                "profiles:campus-assignment-detail",
                args=[1],
            ),
            fetch_redirect_response=False,
        )
        

@override_settings(USE_TZ=True)
class CampusAssignmentServiceTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.admin = User.objects.create_superuser(
            email="campus-assignment-admin@example.test",
            password="Campus-Assignment-Fixture-983!",
        )
        cls.student_actor = User.objects.create_student(
            email="campus-assignment-student@example.test",
            password="Campus-Assignment-Fixture-982!",
            date_of_birth=date(2000, 1, 1),
        )

    def setUp(self) -> None:
        self.student = Student(pk=1)
        self.year = AcademicYear(pk=1)
        self.campus = Campus(pk=1)
        self.destination = Campus(pk=2)
        self.arrived = datetime(2025, 9, 2, 9, 15, 29, tzinfo=datetime_timezone.utc)
        self.assignment = StudentAssignCampus(
            pk=1,
            student=self.student,
            academic_year=self.year,
            campus=self.campus,
            start_date=date(2025, 9, 1),
            campus_arrival_date=self.arrived,
        )

    def test_assign_passes_empty_arrival_to_save_if_timestamp_is_unknown(
        self,
    ) -> None:
        with (
            patch.object(
                CampusAssignmentService,
                "_lock_student",
            ),

            patch.object(
                AcademicYearService,
                "lock_for_reference",
                return_value=self.year,
            ) as lock_year,

            patch.object(
                CampusAssignmentService,
                "_lock_available_campus",
                return_value=self.campus,
            ) as lock_campus,

            patch.object(
                StudentAssignCampus.objects,
                "for_student",
            ) as assignments,

            patch.object(
                CampusAssignmentService,
                "_save",
                side_effect=lambda item: item,
            ) as save,
        ):
            rows = assignments.return_value.filter.return_value
            rows.filter.return_value.exists.return_value = False

            result = CampusAssignmentService.assign_student(
                actor=self.admin,
                student=self.student,
                campus=self.campus,
                academic_year=self.year,
                start_date=self.assignment.start_date,
            )

        self.assertIsNone(result.campus_arrival_date)

        self.assertEqual(
            result.status,
            StudentAssignCampus.AssignmentStatus.ACTIVE,
        )

        save.assert_called_once_with(result)

        lock_year.assert_called_once_with(
            self.year,
            require_active=True,
        )

        lock_campus.assert_called_once_with(
            self.campus,
        )

    def test_transfer_preserves_the_source_timestamp(self) -> None:
        status = StudentAssignCampus.AssignmentStatus

        with (
            patch.object(
                CampusAssignmentService,
                "_lock_student",
            ),

            patch.object(
                StudentAssignCampus.objects,
                "for_student",
            ) as assignments,

            patch.object(
                AcademicYearService,
                "lock_for_reference",
                return_value=self.year,
            ) as lock_year,

            patch.object(
                CampusAssignmentService,
                "_lock_available_campus",
                return_value=self.destination,
            ) as lock_campus,

            patch.object(CampusAssignmentService, "_check_building_end") as check_building_end,

            patch.object(
                CampusAssignmentService,
                "_save",
                side_effect=lambda item, *fields: item,
            ) as save,
        ):
            rows = (
                assignments.return_value
                .filter.return_value
                .active.return_value
            )

            rows.select_for_update.return_value.order_by.return_value.__getitem__.return_value = [
                self.assignment,
            ]

            result = CampusAssignmentService.transfer_student(
                actor=self.admin,
                student=self.student,
                new_campus=self.destination,
                academic_year=self.year,
                start_date=date(2025, 10, 1),
                expected_assignment_id=self.assignment.pk,
            )

        self.assertEqual(
            self.assignment.status,
            status.TRANSFERRED,
        )

        self.assertEqual(
            self.assignment.campus_arrival_date,
            self.arrived,
        )

        self.assertEqual(
            self.assignment.end_date,
            result.start_date,
        )

        self.assertEqual(
            result.campus_id,
            self.destination.pk,
        )

        self.assertEqual(result.status, status.ACTIVE)
        self.assertIsNone(result.campus_arrival_date)
        self.assertEqual(save.call_count, 2)
        check_building_end.assert_called_once_with(self.assignment, result.start_date)

        lock_year.assert_called_once_with(
            self.year,
            require_active=True,
        )

        lock_campus.assert_called_once_with(
            self.destination,
            field_name="new_campus",
        )
        
    def test_stale_transfer_rejects_the_new_current_assignment(self) -> None:
        with (
            patch.object(CampusAssignmentService, "_lock_student"),
            patch.object(StudentAssignCampus.objects, "for_student") as assignments,
            patch.object(CampusAssignmentService, "_save") as save,
        ):
            rows = assignments.return_value.filter.return_value.active.return_value
            rows.select_for_update.return_value.order_by.return_value.__getitem__.return_value = [
                self.assignment,
            ]

            with self.assertRaises(ConflictError):
                CampusAssignmentService.transfer_student(
                    actor=self.admin,
                    student=self.student,
                    new_campus=self.destination,
                    academic_year=self.year,
                    start_date=date(2025, 10, 1),
                    expected_assignment_id=99,
                )

        save.assert_not_called()

    def test_service_rejects_future_arrival_before_updating(self) -> None:
        with patch.object(CampusAssignmentService, "_lock_assignment") as lock:
            with self.assertRaises(ValidationError) as error:
                CampusAssignmentService.record_arrival(
                    actor=self.admin,
                    assignment=self.assignment,
                    campus_arrival_date=timezone.now() + timedelta(days=1),
                )

        self.assertIn("campus_arrival_date", error.exception.message)
        lock.assert_not_called()

    def test_arrival_correction_preserves_assignment_status(self) -> None:
        self.assignment.status = StudentAssignCampus.AssignmentStatus.ENDED
        timestamp = self.arrived - timedelta(minutes=5)
        with (
            patch.object(CampusAssignmentService, "_lock_assignment", return_value=self.assignment),
            patch.object(CampusAssignmentService, "_save", return_value=self.assignment) as save,
        ):
            result = CampusAssignmentService.record_arrival(
                actor=self.admin, assignment=self.assignment, campus_arrival_date=timestamp
            )

        self.assertEqual(result.campus_arrival_date, timestamp)
        self.assertEqual(result.status, StudentAssignCampus.AssignmentStatus.ENDED)
        save.assert_called_once_with(self.assignment, ("campus_arrival_date",))

    def test_direct_arrival_write_requires_admin(self) -> None:
        with patch.object(CampusAssignmentService, "_lock_assignment") as lock:
            with self.assertRaises(PermissionDenied):
                CampusAssignmentService.record_arrival(
                    actor=self.student_actor, assignment=self.assignment, campus_arrival_date=self.arrived
                )
        lock.assert_not_called()

    def test_ending_an_assignment_requires_a_later_end_date(self) -> None:
        with (
            patch.object(CampusAssignmentService, "_lock_assignment", return_value=self.assignment),
            patch.object(CampusAssignmentService, "_save") as save,
        ):
            with self.assertRaises(ValidationError):
                CampusAssignmentService.end_assignment(
                    actor=self.admin,
                    assignment=self.assignment,
                    end_date=self.assignment.start_date,
                )

        save.assert_not_called()
