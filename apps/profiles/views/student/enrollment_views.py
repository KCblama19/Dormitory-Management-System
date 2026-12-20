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
    EnrollmentCorrectionForm,
    EnrollmentEndForm,
    EnrollmentClosureConfirmationForm,
    EnrollmentStatusConfirmationForm,
    UpdateEnrollmentForm,
    PrimaryEnrollmentConfirmationForm,
    EnrollmentProgressionForm,
    EnrollmentDirectoryFilterForm,
)
from apps.profiles.student.models.enrollment import StudentEnrollment
from apps.profiles.student.services.enrollment_service import EnrollmentService
from apps.profiles.student.services.academic_reference_service import academic_reference


ENROLLMENT_LIFECYCLE_ACTIONS = {
    "suspend": {
        "key": "suspend",
        "label": "Suspend enrollment",
        "url_name": "profiles:enrollment-suspend",
        "icon": "bi-pause-circle",
        "button_class": "btn-outline-warning",
        "confirm_class": "btn-warning",
        "description": (
            "Temporarily suspend academic study. The enrollment "
            "will no longer be active or primary."
        ),
        "requires_end_date": False,
    },
    "defer": {
        "key": "defer",
        "label": "Defer enrollment",
        "url_name": "profiles:enrollment-defer",
        "icon": "bi-calendar-event",
        "button_class": "btn-outline-secondary",
        "confirm_class": "btn-primary",
        "description": (
            "Defer academic study without permanently closing "
            "the enrollment. Its primary designation will be removed."
        ),
        "requires_end_date": False,
    },
    "activate": {
        "key": "activate",
        "label": "Resume enrollment",
        "url_name": "profiles:enrollment-activate",
        "icon": "bi-play-circle",
        "button_class": "btn-outline-success",
        "confirm_class": "btn-success",
        "description": (
            "Resume academic study. The enrollment will become "
            "active but will not automatically become primary."
        ),
        "requires_end_date": False,
    },
    "complete": {
        "key": "complete",
        "label": "Complete enrollment",
        "url_name": "profiles:enrollment-complete",
        "icon": "bi-check-circle",
        "button_class": "btn-outline-primary",
        "confirm_class": "btn-primary",
        "description": (
            "Record successful academic completion and permanently "
            "close this enrollment. Its history will be retained."
        ),
        "requires_end_date": True,
    },
    "withdraw": {
        "key": "withdraw",
        "label": "Withdraw enrollment",
        "url_name": "profiles:enrollment-withdraw",
        "icon": "bi-x-circle",
        "button_class": "btn-outline-danger",
        "confirm_class": "btn-danger",
        "description": (
            "Withdraw the student from this academic enrollment. "
            "The record will be closed and its history retained."
        ),
        "requires_end_date": True,
    },
}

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
    """
    Display a searchable directory of authorized academic records.

    Administrators can inspect all enrollments. Students can only
    inspect enrollment records belonging to their own profile.
    """

    template_name = "profiles/enrollments/list.html"
    context_object_name = "enrollments"
    paginate_by = 25

    @cached_property
    def filter_form(self) -> EnrollmentDirectoryFilterForm:
        """Validate directory filters once per request."""
        return EnrollmentDirectoryFilterForm(
            self.request.GET,
            actor=self.request.user,
        )

    def get_queryset(self) -> QuerySet[StudentEnrollment]:
        # Apply ownership restrictions before accepting any filters.
        enrollments = super().get_queryset()

        if not self.filter_form.is_valid():
            return enrollments.none()

        filters = self.filter_form.cleaned_data

        if filters["q"]:
            enrollments = enrollments.search(
                filters["q"],
            )

        if filters["academic_year"]:
            enrollments = enrollments.for_academic_year(
                filters["academic_year"],
            )

        if filters["program"]:
            enrollments = enrollments.for_program(
                filters["program"],
            )

        if filters["enrollment_status"]:
            enrollments = enrollments.filter(
                enrollment_status=filters["enrollment_status"],
            )

        if filters["primary"]:
            enrollments = enrollments.filter(
                is_primary=(
                    filters["primary"] == "primary"
                ),
            )

        return enrollments.order_by(
            "-academic_year__start_date",
            "-start_date",
            "-pk",
        )

    def get_context_data(self, **kwargs) -> dict:
        context = super().get_context_data(**kwargs)

        actor = self.request.user

        context["filter_form"] = self.filter_form

        context["has_filters"] = any(
            self.request.GET.get(field_name, "").strip()
            for field_name in self.filter_form.fields
        )

        context["can_create_enrollment"] = (
            AcademicPolicy.can_create_enrollment(actor)
        )

        context["can_correct_enrollments"] = (
            AcademicPolicy.is_global_admin(actor)
        )

        context["title"] = (
            "Enrollments"
            if AcademicPolicy.is_global_admin(actor)
            else "My enrollments"
        )

        return context
    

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
        
        context["can_manage_lifecycle"] = (
            AcademicPolicy.can_change_enrollment_status(
                actor,
                enrollment,
            )
        )

        context["lifecycle_actions"] = []
        context["resume_blocked_reason"] = ""

        context["expected_updated_at"] = (
            enrollment.updated_at.isoformat()
        )

        if context["can_manage_lifecycle"]:
            status = StudentEnrollment.EnrollmentStatus

            action_keys = []

            if enrollment.enrollment_status == status.ACTIVE:
                action_keys = [
                    "suspend",
                    "defer",
                    "complete",
                    "withdraw",
                ]

            elif enrollment.enrollment_status in {
                status.SUSPENDED,
                status.DEFERRED,
            }:
                if context["program_available"]:
                    action_keys.append("activate")

                else:
                    context["resume_blocked_reason"] = (
                        "This enrollment cannot be resumed while "
                        "its program is unavailable."
                    )

                action_keys.append("withdraw")

            context["lifecycle_actions"] = [
                ENROLLMENT_LIFECYCLE_ACTIONS[key]
                for key in action_keys
            ]
            
        context["can_set_primary"] = (
            AcademicPolicy.can_set_primary_enrollment(
                actor,
                enrollment,
            )
            and enrollment.enrollment_status
            == StudentEnrollment.EnrollmentStatus.ACTIVE
            and not enrollment.is_primary
        )

        context["current_primary"] = None
        context["expected_primary_id"] = 0
        context["expected_primary_updated_at"] = ""

        if context["can_set_primary"]:
            current_primary = (
                StudentEnrollment.objects
                .for_student(enrollment.student_id)
                .filter(annual_review__isnull=True)
                .primary_active()
                .select_related("program")
                .first()
            )

            context["current_primary"] = current_primary

            if current_primary is not None:
                context["expected_primary_id"] = (
                    current_primary.pk
                )

                context["expected_primary_updated_at"] = (
                    current_primary.updated_at.isoformat()
                )
                
        context["can_create_progression"] = (
            AcademicPolicy.can_create_enrollment(actor)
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

    def get_initial(self):
        initial = super().get_initial()
        if self.student is not None and self.student.current_enrollment is None:
            reference = academic_reference(self.student)
            if reference:
                if reference.program_id and Program.objects.available_for_enrollment().filter(pk=reference.program_id).exists():
                    initial["program"] = reference.program_id
                initial["year_of_study"] = reference.year_of_study
                initial["expected_graduation_date"] = reference.expected_graduation_date
        return initial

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

            context["cancel_label"] = self.student.full_name

        else:
            context["cancel_url"] = reverse(
                "profiles:enrollment-list",
            )

            context["cancel_label"] = "Enrollments"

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


class EnrollmentProgressionView(EnrollmentCreateView):
    """
    Create a later academic enrollment without modifying
    the student's previous academic record.
    """

    form_class = EnrollmentProgressionForm

    extra_context = {
        "title": "Record academic progression",
    }

    @cached_property
    def source_enrollment(self) -> StudentEnrollment:
        """Resolve the source record after administrative authorization."""
        return get_object_or_404(
            StudentEnrollment.objects.select_related(
                "student",
                "program",
                "academic_year",
            ),
            pk=self.kwargs["pk"],
        )

    @cached_property
    def student(self) -> Student:
        """Keep progression bound to the source record's student."""
        return self.source_enrollment.student

    def get_form_kwargs(self) -> dict:
        kwargs = super().get_form_kwargs()

        kwargs["source_enrollment"] = self.source_enrollment

        return kwargs

    def get_context_data(self, **kwargs) -> dict:
        context = super().get_context_data(**kwargs)

        context["source_enrollment"] = self.source_enrollment

        context["cancel_url"] = reverse(
            "profiles:enrollment-detail",
            kwargs={"pk": self.source_enrollment.pk},
        )

        context["cancel_label"] = "Enrollment details"

        return context
    
    def save_enrollment(
        self,
        form: BaseForm,
    ) -> StudentEnrollment:
        data = form.cleaned_data.copy()

        # Ownership is determined by the source enrollment,
        # never by a submitted student identifier.
        data.pop("student", None)

        return EnrollmentService.create_progression(
            actor=self.request.user,
            source_enrollment=self.source_enrollment,
            **data,
        )

    def enrollment_saved(
        self,
        enrollment: StudentEnrollment,
    ) -> HttpResponse:
        messages.success(
            self.request,
            "The next academic enrollment has been created. "
            "The previous enrollment remains unchanged.",
        )

        return redirect(
            "profiles:enrollment-detail",
            pk=enrollment.pk,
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
    

class EnrollmentStatusView(EnrollmentAdminMixin, View):
    """
    Execute confirmed academic enrollment operations.

    All mutations use POST. The URL determines the operation,
    while the service validates the locked enrollment record.
    """

    action: str = ""

    form_class = EnrollmentStatusConfirmationForm

    operations = {
        "activate": (
            EnrollmentService.activate_enrollment,
            "Enrollment resumed successfully.",
        ),
        "suspend": (
            EnrollmentService.suspend_enrollment,
            "Enrollment suspended successfully.",
        ),
        "defer": (
            EnrollmentService.defer_enrollment,
            "Enrollment deferred successfully.",
        ),
        "set-primary": (
            EnrollmentService.set_primary_enrollment,
            "Primary enrollment updated.",
        ),
    }

    def post(
        self,
        request: HttpRequest,
        pk: int,
    ) -> HttpResponse:
        enrollment = get_object_or_404(
            StudentEnrollment,
            pk=pk,
        )

        operation, success_message = self.operations[self.action]

        # Primary enrollment confirmation is implemented separately
        # during the next milestone. Preserve its existing contract.
        form_class = (
            PrimaryEnrollmentConfirmationForm
            if self.action == "set-primary"
            else self.form_class
        )

        form = form_class(request.POST)

        if not form.is_valid():
            self.add_form_errors(request, form)
            return self.redirect_to_enrollment(enrollment)

        data = form.cleaned_data

        try:
            operation(
                actor=request.user,
                enrollment=enrollment,
                **data,
            )

        except PermissionDenied as exc:
            raise HttpPermissionDenied(exc.message) from exc

        except NotFoundError as exc:
            raise Http404(exc.message) from exc

        except (ConflictError, ValidationError) as exc:
            self.add_domain_errors(
                request,
                exc.message,
            )

        else:
            messages.success(
                request,
                success_message,
            )

        return self.redirect_to_enrollment(enrollment)

    @staticmethod
    def redirect_to_enrollment(
        enrollment: StudentEnrollment,
    ) -> HttpResponse:
        """Return to the authoritative enrollment detail page."""
        return redirect(
            "profiles:enrollment-detail",
            pk=enrollment.pk,
        )

    @staticmethod
    def add_form_errors(
        request: HttpRequest,
        form: BaseForm,
    ) -> None:
        """Display readable validation feedback after redirecting."""
        for field_name, errors in form.errors.items():
            if field_name in {
                "expected_updated_at",
                "expected_primary_id",
                "expected_primary_updated_at",
            }:
                messages.error(
                    request,
                    "The enrollment confirmation is missing or invalid. "
                    "Review the record and try again.",
                )
                continue

            field = form.fields.get(field_name)
            label = field.label if field else None

            for error in errors:
                message = (
                    f"{label}: {error}"
                    if label
                    else str(error)
                )

                messages.error(request, message)

    @staticmethod
    def add_domain_errors(
        request: HttpRequest,
        error_message,
    ) -> None:
        """Translate structured domain errors into ordinary messages."""
        if isinstance(error_message, dict):
            for errors in error_message.values():
                if isinstance(errors, (list, tuple)):
                    for error in errors:
                        messages.error(request, str(error))
                else:
                    messages.error(request, str(errors))
        else:
            messages.error(request, str(error_message))


class EnrollmentEndView(EnrollmentStatusView):
    """Complete or withdraw an enrollment using a confirmed end date."""

    form_class = EnrollmentClosureConfirmationForm

    operations = {
        "complete": (
            EnrollmentService.complete_enrollment,
            "Enrollment completed successfully.",
        ),
        "withdraw": (
            EnrollmentService.withdraw_enrollment,
            "Enrollment withdrawn successfully.",
        ),
    }
