from datetime import date, datetime, timezone
from unittest.mock import Mock, patch

from django.contrib.auth.models import AnonymousUser
from django.contrib.messages.storage.cookie import CookieStorage
from django.core.exceptions import PermissionDenied as HttpPermissionDenied
from django.core.exceptions import ValidationError as DjangoValidationError
from django.test import RequestFactory, SimpleTestCase, TestCase, override_settings
from django.urls import include, path, resolve, reverse

from apps.accounts.models import User
from apps.core.exceptions import PermissionDenied, ValidationError
from apps.profiles.student.forms.enrollment_forms import EnrollmentEndForm, UpdateEnrollmentForm
from apps.profiles.student.models.enrollment import StudentEnrollment
from apps.profiles.student.models.program import Program
from apps.profiles.student.services.enrollment_service import EnrollmentService
from apps.profiles.views.student.enrollment_views import EnrollmentListView, EnrollmentStatusView

urlpatterns = [path("profiles/", include("apps.profiles.urls"))]


def account(account_type: User.AccountType) -> User:
    """Return an unsaved actor with the real account model's policy attributes."""
    return User(
        account_type=account_type,
        accountStatus=User.AccountStatus.ACTIVE,
        is_active=True,
    )


@override_settings(ROOT_URLCONF=__name__, LOGIN_URL="/accounts/login/")
class EnrollmentViewTests(SimpleTestCase):
    def setUp(self) -> None:
        self.factory = RequestFactory()

    def test_anonymous_read_redirects_to_login(self) -> None:
        url = reverse("profiles:enrollment-list")
        request = self.factory.get(url)
        request.user = AnonymousUser()

        response = resolve(url).func(request)

        self.assertRedirects(
            response,
            f"/accounts/login/?next={url}",
            fetch_redirect_response=False,
        )

    def test_staff_cannot_read_enrollments(self) -> None:
        url = reverse("profiles:enrollment-list")
        request = self.factory.get(url)
        request.user = account(User.AccountType.STAFF)

        with self.assertRaises(HttpPermissionDenied):
            resolve(url).func(request)

    def test_student_reads_are_filtered_to_their_account(self) -> None:
        actor = account(User.AccountType.STUDENT)
        request = self.factory.get(reverse("profiles:enrollment-list"))
        request.user = actor
        view = EnrollmentListView()
        view.setup(request)

        with patch.object(StudentEnrollment.objects, "select_related") as select_related:
            enrollments = select_related.return_value
            view.get_queryset()

        enrollments.filter.assert_called_once_with(student__user_id=actor.pk)

    def test_student_cannot_suspend_an_enrollment(self) -> None:
        url = reverse("profiles:enrollment-suspend", args=[1])
        request = self.factory.post(url)
        request.user = account(User.AccountType.STUDENT)

        with self.assertRaises(HttpPermissionDenied):
            resolve(url).func(request, pk=1)

    def test_admin_cannot_change_primary_enrollment_with_get(self) -> None:
        url = reverse("profiles:enrollment-set-primary", args=[1])
        request = self.factory.get(url)
        request.user = account(User.AccountType.ADMIN)

        response = resolve(url).func(request, pk=1)

        self.assertEqual(response.status_code, 405)

    def test_admin_post_passes_actor_and_enrollment_to_the_service(self):
        url = reverse(
            "profiles:enrollment-set-primary",
            args=[1],
        )

        version = datetime(
            2026, 12, 1, 10, 0,
            tzinfo=timezone.utc,
        )

        request = self.factory.post(
            url,
            {
                "expected_updated_at": version.isoformat(),
                "expected_primary_id": "0",
                "expected_primary_updated_at": "",
            },
        )

        request.user = account(User.AccountType.ADMIN)
        request._messages = CookieStorage(request)

        enrollment = StudentEnrollment(pk=1)
        operation = Mock(return_value=enrollment)

        with (
            patch(
                "apps.profiles.views.student.enrollment_views.get_object_or_404",
                return_value=enrollment,
            ),
            patch.dict(
                EnrollmentStatusView.operations,
                {
                    "set-primary": (
                        operation,
                        "Primary enrollment updated.",
                    ),
                },
            ),
        ):
            response = resolve(url).func(
                request,
                pk=1,
            )

        operation.assert_called_once_with(
            actor=request.user,
            enrollment=enrollment,
            expected_updated_at=version,
            expected_primary_id=0,
            expected_primary_updated_at=None,
        )

        self.assertRedirects(
            response,
            reverse(
                "profiles:enrollment-detail",
                args=[1],
            ),
            fetch_redirect_response=False,
        )
        
    def test_update_form_excludes_ownership_and_lifecycle_fields(self) -> None:
        self.assertEqual(
            set(UpdateEnrollmentForm.base_fields),
            {"program", "year_of_study", "start_date", "expected_graduation_date"},
        )

    def test_completion_and_withdrawal_require_an_end_date(self) -> None:
        form = EnrollmentEndForm(data={})

        self.assertFalse(form.is_valid())
        self.assertIn("end_date", form.errors)

    def test_model_does_not_compare_a_missing_start_date(self) -> None:
        enrollment = StudentEnrollment(
            enrollment_status=(
                StudentEnrollment.EnrollmentStatus.COMPLETED
            ),
            is_primary=False,
            end_date=date(2027, 8, 31),
        )

        # Model.clean() must not attempt to compare dates when
        # the required start date is missing. Field validation
        # remains responsible for reporting that omission.
        enrollment.clean()


class EnrollmentServiceTests(TestCase):
    def setUp(self) -> None:
        self.admin = User.objects.create_superuser(
            email="enrollment-service@example.test", password="FictionalEnrollmentFixture!",
        )
        self.enrollment = StudentEnrollment(
            pk=1,
            student_id=1,
            start_date=date(2026, 9, 1),
            is_primary=True,
        )

    def test_direct_service_call_requires_admin(self) -> None:
        student = account(User.AccountType.STUDENT)

        with patch.object(EnrollmentService, "_lock_enrollment") as lock:
            with self.assertRaises(PermissionDenied):
                EnrollmentService.suspend_enrollment(actor=student, enrollment=self.enrollment)

        lock.assert_not_called()

    def test_suspension_and_deferral_clear_the_primary_flag(self) -> None:
        operations = (
            (EnrollmentService.suspend_enrollment, StudentEnrollment.EnrollmentStatus.SUSPENDED),
            (EnrollmentService.defer_enrollment, StudentEnrollment.EnrollmentStatus.DEFERRED),
        )
        for operation, new_status in operations:
            with self.subTest(status=new_status):
                self.enrollment.enrollment_status = StudentEnrollment.EnrollmentStatus.ACTIVE
                self.enrollment.is_primary = True
                with (
                    patch.object(
                        EnrollmentService, "_lock_enrollment", return_value=self.enrollment
                    ),
                    patch.object(self.enrollment, "full_clean"),
                    patch.object(self.enrollment, "save") as save,
                ):
                    result = operation(actor=self.admin, enrollment=self.enrollment)

                self.assertEqual(result.enrollment_status, new_status)
                self.assertFalse(result.is_primary)
                save.assert_called_once_with(
                    update_fields=("enrollment_status", "is_primary", "updated_at")
                )

    def test_completion_with_invalid_end_date_leaves_state_unchanged(self) -> None:
        with patch.object(
            EnrollmentService, "_lock_enrollment", return_value=self.enrollment
        ):
            with self.assertRaises(ValidationError) as error:
                EnrollmentService.complete_enrollment(
                    actor=self.admin,
                    enrollment=self.enrollment,
                    end_date=self.enrollment.start_date,
                )

        self.assertIn("end_date", error.exception.message)
        self.assertEqual(self.enrollment.enrollment_status, StudentEnrollment.EnrollmentStatus.ACTIVE)
        self.assertTrue(self.enrollment.is_primary)

    def test_program_and_date_edits_translate_django_validation(self) -> None:
        with (
            patch.object(EnrollmentService, "_lock_enrollment", return_value=self.enrollment),
            patch.object(
                self.enrollment,
                "full_clean",
                side_effect=DjangoValidationError({"year_of_study": "Invalid year."}),
            ),
            patch.object(self.enrollment, "save") as save,
        ):
            with self.assertRaises(ValidationError) as error:
                EnrollmentService.update_enrollment(
                    actor=self.admin,
                    enrollment=self.enrollment,
                    program=Program(),
                    start_date=self.enrollment.start_date,
                    expected_graduation_date=None,
                    year_of_study=1,
                )

        self.assertIn("year_of_study", error.exception.message)
        save.assert_not_called()
