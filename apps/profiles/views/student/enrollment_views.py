from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin, UserPassesTestMixin
from django.core.exceptions import PermissionDenied as HttpPermissionDenied
from django.db.models import QuerySet
from django.forms.forms import BaseForm
from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import get_object_or_404, redirect
from django.utils.functional import cached_property
from django.views import View
from django.views.generic import DetailView, FormView, ListView
from django.urls import reverse

from apps.profiles.student.models.student_models import Student
from apps.profiles.student.models.program import Program
from apps.core.exceptions import ConflictError, NotFoundError, PermissionDenied, ValidationError
from apps.core.policies import AcademicPolicy
from apps.profiles.student.forms.enrollment_forms import (
    CreateEnrollmentForm,
    EnrollmentEndForm,
    UpdateEnrollmentForm,
    EnrollmentCorrectionForm
)
from apps.profiles.student.models.enrollment import StudentEnrollment
from apps.profiles.student.services.enrollment_service import EnrollmentService


class EnrollmentReadMixin(LoginRequiredMixin, UserPassesTestMixin):
    """Limit enrollment reads to admins and to the owner of each record."""

    def test_func(self) -> bool:
        return AcademicPolicy.can_view_enrollment(self.request.user)

    def get_queryset(self) -> QuerySet[StudentEnrollment]:
        actor = self.request.user
        enrollments = StudentEnrollment.objects.select_related(
            "student", "program", "academic_year"
        )
        if AcademicPolicy.is_global_admin(actor):
            return enrollments
        return enrollments.filter(student__user_id=actor.pk)


class EnrollmentListView(EnrollmentReadMixin, ListView):
    """List the enrollments visible to the current actor."""

    template_name = "profiles/enrollments/list.html"
    context_object_name = "enrollments"
    paginate_by = 25

    def get_queryset(self) -> QuerySet[StudentEnrollment]:
        return super().get_queryset().order_by("-start_date", "-pk")


class EnrollmentDetailView(EnrollmentReadMixin, DetailView):
    """
    Display an academic enrollment to its owner or a global admin.

    Historical enrollments remain visible regardless of whether
    their academic year or program is still active.
    """

    template_name = "profiles/enrollments/detail.html"
    context_object_name = "enrollment"

    def get_queryset(self) -> QuerySet[StudentEnrollment]:
        return super().get_queryset().select_related(
            "program__degree",
            "program__major",
            "program__major__department",
        )

    def get_object(self, queryset=None) -> StudentEnrollment:
        enrollment = super().get_object(queryset)

        if not AcademicPolicy.can_view_enrollment(
            self.request.user,
            enrollment,
        ):
            raise HttpPermissionDenied

        return enrollment

    def get_context_data(self, **kwargs) -> dict:
        context = super().get_context_data(**kwargs)

        enrollment = self.object
        actor = self.request.user

        context["can_correct_enrollment"] = (
            AcademicPolicy.can_update_enrollment(
                actor,
                enrollment,
            )
        )

        context["program_available"] = (
            Program.objects.available_for_enrollment()
            .filter(pk=enrollment.program_id)
            .exists()
        )

        context["profile_url"] = (
            reverse(
                "profiles:student-detail",
                kwargs={"pk": enrollment.student_id},
            )
            + "#enrollment-history"
        )

        return context
    
    
class EnrollmentAdminMixin(LoginRequiredMixin, UserPassesTestMixin):
    """Require an active global admin before loading forms for academic writes."""

    def test_func(self) -> bool:
        return AcademicPolicy.is_global_admin(self.request.user)


class EnrollmentFormView(EnrollmentAdminMixin, FormView):
    """Send validated form data to the service and display domain errors."""

    template_name = "profiles/enrollments/form.html"

    def form_valid(self, form: BaseForm) -> HttpResponse:
        try:
            enrollment = self.save_enrollment(form)
        except PermissionDenied as exc:
            raise HttpPermissionDenied(exc.message) from exc
        except NotFoundError as exc:
            raise Http404(exc.message) from exc
        except (ConflictError, ValidationError) as exc:
            if isinstance(exc.message, dict):
                for field, errors in exc.message.items():
                    form.add_error(field if field in form.fields else None, errors)
            else:
                form.add_error(None, exc.message)
            return self.form_invalid(form)

        return self.enrollment_saved(enrollment)
    
    def enrollment_saved(
        self,
        enrollment: StudentEnrollment,
    ) -> HttpResponse:
        """Choose the destination after a successful enrollment write."""
        return redirect(
            "profiles:enrollment-detail",
            pk=enrollment.pk,
        )
        
    def save_enrollment(self, form: BaseForm) -> StudentEnrollment:
        """Run the service operation implemented by the concrete view."""
        raise NotImplementedError


class EnrollmentCreateView(EnrollmentFormView):
    """
    Register an active academic enrollment.

    The same view supports both global enrollment creation and
    creation directly from an existing student's profile.
    """

    template_name = "profiles/enrollments/create.html"
    form_class = CreateEnrollmentForm

    extra_context = {
        "title": "Add enrollment",
    }

    def test_func(self) -> bool:
        return AcademicPolicy.can_create_enrollment(
            self.request.user,
        )

    @cached_property
    def student(self) -> Student | None:
        """
        Resolve the student identified by the profile-scoped route.

        This property is accessed after the view's authorization check.
        """
        student_pk = self.kwargs.get("student_pk")

        if student_pk is None:
            return None

        return get_object_or_404(
            Student,
            pk=student_pk,
        )

    def get_form_kwargs(self) -> dict:
        kwargs = super().get_form_kwargs()
        kwargs["student"] = self.student

        return kwargs

    def get_context_data(self, **kwargs) -> dict:
        context = super().get_context_data(**kwargs)

        context["selected_student"] = self.student

        if self.student is not None:
            context["cancel_url"] = (
                reverse(
                    "profiles:student-detail",
                    kwargs={"pk": self.student.pk},
                )
                + "#academic-information"
            )
        else:
            context["cancel_url"] = reverse(
                "profiles:student-list",
            )

        return context

    def save_enrollment(
        self,
        form: BaseForm,
    ) -> StudentEnrollment:
        """Create the enrollment through the shared domain service."""
        data = form.cleaned_data.copy()

        if self.student is not None:
            # The route, rather than the submitted form, determines
            # ownership of a profile-scoped enrollment.
            data["student"] = self.student

        return EnrollmentService.create_enrollment(
            actor=self.request.user,
            enrollment_status=(
                StudentEnrollment.EnrollmentStatus.ACTIVE
            ),
            require_active_year=True,
            **data,
        )

    def enrollment_saved(
        self,
        enrollment: StudentEnrollment,
    ) -> HttpResponse:
        messages.success(
            self.request,
            "Academic enrollment created successfully.",
        )

        profile_url = reverse(
            "profiles:student-detail",
            kwargs={"pk": enrollment.student_id},
        )

        return redirect(
            f"{profile_url}#academic-information",
        )

class EnrollmentTargetMixin:
    """Resolve the enrollment identified by the URL after authorization."""

    @cached_property
    def enrollment(self) -> StudentEnrollment:
        return get_object_or_404(StudentEnrollment, pk=self.kwargs["pk"])

    def get_context_data(self, **kwargs) -> dict:
        context = super().get_context_data(**kwargs)
        context["enrollment"] = self.enrollment
        return context


class EnrollmentUpdateView(
    EnrollmentTargetMixin,
    EnrollmentFormView,
):
    """Correct an existing student's academic enrollment."""

    template_name = "profiles/enrollments/update.html"
    form_class = EnrollmentCorrectionForm

    extra_context = {
        "title": "Correct enrollment",
    }

    def test_func(self) -> bool:
        return (
            super().test_func()
            and AcademicPolicy.can_update_enrollment(
                self.request.user,
                self.enrollment,
            )
        )

    def get_initial(self) -> dict:
        enrollment = self.enrollment

        return {
            "program": enrollment.program_id,
            "year_of_study": enrollment.year_of_study,
            "start_date": enrollment.start_date,
            "expected_graduation_date": (
                enrollment.expected_graduation_date
            ),
            "expected_updated_at": (
                enrollment.updated_at.isoformat()
            ),
        }

    def get_form_kwargs(self) -> dict:
        kwargs = super().get_form_kwargs()

        kwargs["enrollment"] = self.enrollment

        return kwargs

    def get_context_data(self, **kwargs) -> dict:
        context = super().get_context_data(**kwargs)

        context["detail_url"] = reverse(
            "profiles:enrollment-detail",
            kwargs={"pk": self.enrollment.pk},
        )

        return context

    def save_enrollment(
        self,
        form: BaseForm,
    ) -> StudentEnrollment:
        return EnrollmentService.update_enrollment(
            actor=self.request.user,
            enrollment=self.enrollment,
            **form.cleaned_data,
        )

    def enrollment_saved(
        self,
        enrollment: StudentEnrollment,
    ) -> HttpResponse:
        messages.success(
            self.request,
            "Academic enrollment corrected successfully.",
        )

        return super().enrollment_saved(enrollment)
    

class EnrollmentEndView(EnrollmentTargetMixin, EnrollmentFormView):
    """Complete or withdraw the enrollment with an explicit end date."""

    form_class = EnrollmentEndForm
    action: str = ""
    operations = {
        "complete": EnrollmentService.complete_enrollment,
        "withdraw": EnrollmentService.withdraw_enrollment,
    }

    def test_func(self) -> bool:
        return super().test_func() and AcademicPolicy.can_change_enrollment_status(
            self.request.user, self.enrollment
        )

    def get_context_data(self, **kwargs) -> dict:
        context = super().get_context_data(**kwargs)
        context["title"] = {
            "complete": "Complete enrollment",
            "withdraw": "Withdraw enrollment",
        }[self.action]
        return context

    def save_enrollment(self, form: BaseForm) -> StudentEnrollment:
        operation = self.operations[self.action]
        return operation(
            actor=self.request.user, enrollment=self.enrollment, **form.cleaned_data
        )


class EnrollmentStatusView(EnrollmentAdminMixin, View):
    """Perform a status or primary-enrollment change without additional input."""

    action: str = ""
    operations = {
        "activate": (EnrollmentService.activate_enrollment, "Enrollment activated."),
        "suspend": (EnrollmentService.suspend_enrollment, "Enrollment suspended."),
        "defer": (EnrollmentService.defer_enrollment, "Enrollment deferred."),
        "set-primary": (EnrollmentService.set_primary_enrollment, "Primary enrollment updated."),
    }

    def post(self, request: HttpRequest, pk: int) -> HttpResponse:
        enrollment = get_object_or_404(StudentEnrollment, pk=pk)
        operation, success_message = self.operations[self.action]

        try:
            operation(actor=request.user, enrollment=enrollment)
        except PermissionDenied as exc:
            raise HttpPermissionDenied(exc.message) from exc
        except NotFoundError as exc:
            raise Http404(exc.message) from exc
        except (ConflictError, ValidationError) as exc:
            messages.error(request, str(exc.message))
        else:
            messages.success(request, success_message)

        return redirect("profiles:enrollment-detail", pk=enrollment.pk)
