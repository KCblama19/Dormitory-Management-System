from django.contrib.auth.mixins import LoginRequiredMixin, UserPassesTestMixin
from django.core.exceptions import PermissionDenied as HttpPermissionDenied
from django.db.models import QuerySet
from django.forms.forms import BaseForm
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect
from django.utils.functional import cached_property
from django.views.generic import DetailView, FormView, ListView
from django.contrib import messages
from django.urls import reverse

from apps.core.exceptions import ConflictError, NotFoundError, PermissionDenied, ValidationError
from apps.core.policies import AcademicPolicy
from apps.profiles.student.forms.campus_assignment_forms import (
    CampusArrivalCorrectionForm,
    CampusPlacementEndForm,
    CampusPlacementTransferForm,
    CreateCampusPlacementForm,
    CampusPlacementDirectoryFilterForm,
)
from apps.profiles.student.models.student_models import Student
from apps.profiles.student.models.campus_assignment import StudentAssignCampus
from apps.profiles.student.services.campus_assignment_service import CampusAssignmentService


class CampusAssignmentReadMixin(LoginRequiredMixin, UserPassesTestMixin):
    """Scope campus assignment reads to admins or the student's own records."""

    def test_func(self) -> bool:
        return AcademicPolicy.can_view_campus_assignment(self.request.user)

    def get_queryset(self) -> QuerySet[StudentAssignCampus]:
        actor = self.request.user
        assignments = StudentAssignCampus.objects.select_related(
            "student",
            "campus",
            "campus__university",
            "academic_year",
        )
        if AcademicPolicy.is_global_admin(actor):
            return assignments
        return assignments.filter(student__user_id=actor.pk)


class CampusAssignmentListView(
    CampusAssignmentReadMixin,
    ListView,
):
    """
    Display a searchable directory of authorized campus placements.

    Administrators can inspect institutional placement records.
    Students can inspect only their own current and historical records.
    """

    template_name = "profiles/campus_assignments/list.html"

    context_object_name = "campus_assignments"

    paginate_by = 25

    @cached_property
    def filter_form(self) -> CampusPlacementDirectoryFilterForm:
        """Validate directory filters once per request."""
        return CampusPlacementDirectoryFilterForm(
            self.request.GET,
            actor=self.request.user,
        )

    def get_queryset(self) -> QuerySet[StudentAssignCampus]:
        # Apply ownership restrictions before processing any
        # submitted search terms or filter values.
        placements = super().get_queryset()

        if not self.filter_form.is_valid():
            return placements.none()

        filters = self.filter_form.cleaned_data

        if filters["q"]:
            placements = placements.search(
                filters["q"],
            )

        if filters["academic_year"]:
            placements = placements.for_academic_year(
                filters["academic_year"],
            )

        if filters["campus"]:
            placements = placements.for_campus(
                filters["campus"],
            )

        if filters["status"]:
            placements = placements.filter(
                status=filters["status"],
            )

        return placements.order_by(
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

        context["can_create_campus_assignment"] = (
            AcademicPolicy.can_create_campus_assignment(actor)
        )

        context["title"] = (
            "Campus placements"
            if AcademicPolicy.is_global_admin(actor)
            else "My campus placements"
        )

        return context
    

class CampusAssignmentDetailView(
    CampusAssignmentReadMixin,
    DetailView,
):
    """Display an authorized academic campus placement."""

    template_name = "profiles/campus_assignments/detail.html"

    context_object_name = "campus_assignment"

    def get_object(
        self,
        queryset=None,
    ) -> StudentAssignCampus:
        assignment = super().get_object(queryset)

        if not AcademicPolicy.can_view_campus_assignment(
            self.request.user,
            assignment,
        ):
            raise HttpPermissionDenied

        return assignment

    def get_context_data(self, **kwargs) -> dict:
        """Prepare placement information and authorized management actions."""
        context = super().get_context_data(**kwargs)

        actor = self.request.user
        assignment = self.object

        context["title"] = "Campus placement details"

        context["can_record_arrival"] = (
            AcademicPolicy.can_record_campus_arrival(
                actor,
                assignment,
            )
        )

        context["profile_url"] = (
            reverse(
                "profiles:student-detail",
                kwargs={"pk": assignment.student_id},
            )
            + "#campus-history"
        )

        context["is_current_placement"] = (
            assignment.status
            == StudentAssignCampus.AssignmentStatus.ACTIVE
            and assignment.academic_year.is_current
        )

        context["can_transfer_placement"] = (
            AcademicPolicy.can_transfer_campus_assignment(
                actor,
                assignment,
            )
            and assignment.status
            == StudentAssignCampus.AssignmentStatus.ACTIVE
            and assignment.academic_year.is_active
        )

        context["can_end_placement"] = (
            AcademicPolicy.can_end_campus_assignment(
                actor,
                assignment,
            )
            and assignment.status
            == StudentAssignCampus.AssignmentStatus.ACTIVE
        )

        # Provide a role-appropriate return link to the directory.
        context["campus_directory_url"] = reverse(
            "profiles:campus-assignment-list",
        )

        context["campus_directory_label"] = (
            "Campus placements"
            if AcademicPolicy.is_global_admin(actor)
            else "My campus placements"
        )

        return context
    

class CampusAssignmentFormView(
    LoginRequiredMixin,
    UserPassesTestMixin,
    FormView,
):
    """
    Validate inputs and delegate academic placement writes
    to CampusAssignmentService.
    """

    template_name = "profiles/campus_assignments/form.html"

    def test_func(self) -> bool:
        return AcademicPolicy.is_global_admin(
            self.request.user,
        )

    def form_valid(self, form: BaseForm) -> HttpResponse:
        try:
            assignment = self.save_assignment(form)

        except PermissionDenied as exc:
            raise HttpPermissionDenied(exc.message) from exc

        except NotFoundError as exc:
            raise Http404(exc.message) from exc

        except (ConflictError, ValidationError) as exc:
            if isinstance(exc.message, dict):
                for field, errors in exc.message.items():
                    form.add_error(
                        field if field in form.fields else None,
                        errors,
                    )

            else:
                form.add_error(None, exc.message)

            return self.form_invalid(form)

        return self.assignment_saved(assignment)

    def save_assignment(
        self,
        form: BaseForm,
    ) -> StudentAssignCampus:
        """Execute the concrete view's domain operation."""
        raise NotImplementedError

    def assignment_saved(
        self,
        assignment: StudentAssignCampus,
    ) -> HttpResponse:
        """Provide the default redirect after a successful operation."""
        return redirect(
            "profiles:campus-assignment-detail",
            pk=assignment.pk,
        )


class CampusAssignmentCreateView(CampusAssignmentFormView):
    """
    Register a student's academic campus placement.

    Supports both institution-wide creation and creation from
    an existing student profile.
    """

    template_name = "profiles/campus_assignments/create.html"
    form_class = CreateCampusPlacementForm

    extra_context = {
        "title": "Assign student to campus",
    }

    def test_func(self) -> bool:
        return AcademicPolicy.can_create_campus_assignment(
            self.request.user,
        )

    @cached_property
    def student(self) -> Student | None:
        """
        Resolve the profile-scoped student after authorization.

        The route determines ownership when a student identifier
        is present.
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
        actor = self.request.user

        context["selected_student"] = self.student

        if self.student is not None:
            context["cancel_url"] = (
                reverse(
                    "profiles:student-detail",
                    kwargs={"pk": self.student.pk},
                )
                + "#campus-information"
            )

            context["cancel_label"] = self.student.full_name

        else:
            context["cancel_url"] = reverse(
                "profiles:campus-assignment-list",
            )

            context["cancel_label"] = "Campus placements"

        context["campus_directory_url"] = reverse(
            "profiles:campus-assignment-list",
        )

        context["campus_directory_label"] = (
            "Campus placements"
            if AcademicPolicy.is_global_admin(actor)
            else "My campus placements"
        )
        
        return context

    def save_assignment(
        self,
        form: BaseForm,
    ) -> StudentAssignCampus:
        """Create the placement through the existing domain service."""
        data = form.cleaned_data.copy()

        if self.student is not None:
            # Enforce route ownership independently of the form's
            # disabled student field.
            data["student"] = self.student

        return CampusAssignmentService.assign_student(
            actor=self.request.user,
            **data,
        )

    def assignment_saved(
        self,
        assignment: StudentAssignCampus,
    ) -> HttpResponse:
        messages.success(
            self.request,
            "Campus placement created successfully.",
        )

        profile_url = reverse(
            "profiles:student-detail",
            kwargs={"pk": assignment.student_id},
        )

        return redirect(
            f"{profile_url}#campus-information",
        )
        

class CampusAssignmentTargetView(CampusAssignmentFormView):
    """Resolve the target assignment after the admin access check."""

    @cached_property
    def campus_assignment(self) -> StudentAssignCampus:
        """Resolve the placement after the administrator access check."""
        assignments = StudentAssignCampus.objects.select_related(
            "student",
            "campus",
            "campus__university",
            "academic_year",
        )

        return get_object_or_404(
            assignments,
            pk=self.kwargs["pk"],
        )
        
    def get_context_data(self, **kwargs) -> dict:
        context = super().get_context_data(**kwargs)
        context["campus_assignment"] = self.campus_assignment
        return context


class CampusAssignmentTransferView(CampusAssignmentTargetView):
    """
    Transfer an existing academic campus placement.

    The URL determines the source placement, student and academic
    year. Only destination-specific information comes from the form.
    """

    template_name = "profiles/campus_assignments/transfer.html"

    form_class = CampusPlacementTransferForm

    extra_context = {
        "title": "Transfer campus placement",
    }

    def test_func(self) -> bool:
        return (
            super().test_func()
            and AcademicPolicy.can_transfer_campus_assignment(
                self.request.user,
                self.campus_assignment,
            )
        )

    def get(self, request, *args, **kwargs):
        """
        Avoid presenting an actionable transfer form for a
        placement that cannot currently be transferred.
        """
        assignment = self.campus_assignment

        if (
            assignment.status
            != StudentAssignCampus.AssignmentStatus.ACTIVE
            or not assignment.academic_year.is_active
        ):
            messages.warning(
                request,
                "Only active campus placements in an active "
                "academic year can be transferred.",
            )

            return redirect(
                "profiles:campus-assignment-detail",
                pk=assignment.pk,
            )

        return super().get(request, *args, **kwargs)

    def get_form_kwargs(self) -> dict:
        kwargs = super().get_form_kwargs()

        kwargs["assignment"] = self.campus_assignment

        return kwargs

    def get_context_data(self, **kwargs) -> dict:
        context = super().get_context_data(**kwargs)

        assignment = self.campus_assignment

        context["detail_url"] = reverse(
            "profiles:campus-assignment-detail",
            kwargs={"pk": assignment.pk},
        )

        return context

    def save_assignment(
        self,
        form: BaseForm,
    ) -> StudentAssignCampus:
        """Delegate the transfer to the atomic domain operation."""
        assignment = self.campus_assignment
        data = form.cleaned_data

        return CampusAssignmentService.transfer_student(
            actor=self.request.user,
            student=assignment.student,
            academic_year=assignment.academic_year,
            new_campus=data["new_campus"],
            start_date=data["start_date"],
            campus_arrival_date=data["campus_arrival_date"],
            reason=data["reason"],
            expected_assignment_id=assignment.pk,
            expected_updated_at=data["expected_updated_at"],
            expected_destination_timezone=(
                data["expected_destination_timezone"]
            ),
        )

    def assignment_saved(
        self,
        assignment: StudentAssignCampus,
    ) -> HttpResponse:
        messages.success(
            self.request,
            "Campus placement transferred successfully. "
            "The previous placement remains in the student's history.",
        )

        return super().assignment_saved(assignment)
    

class CampusAssignmentEndView(CampusAssignmentTargetView):
    """
    Close an existing academic campus placement.

    The placement identity is resolved from the URL. All lifecycle
    validation and persistence remain in the domain service.
    """

    template_name = "profiles/campus_assignments/end.html"

    form_class = CampusPlacementEndForm

    extra_context = {
        "title": "End campus placement",
    }

    def test_func(self) -> bool:
        return (
            super().test_func()
            and AcademicPolicy.can_end_campus_assignment(
                self.request.user,
                self.campus_assignment,
            )
        )

    def get(self, request, *args, **kwargs):
        """Do not offer a closure form for an already closed placement."""
        assignment = self.campus_assignment

        if (
            assignment.status
            != StudentAssignCampus.AssignmentStatus.ACTIVE
        ):
            messages.warning(
                request,
                "Only active campus placements can be ended.",
            )

            return redirect(
                "profiles:campus-assignment-detail",
                pk=assignment.pk,
            )

        return super().get(request, *args, **kwargs)

    def get_form_kwargs(self) -> dict:
        kwargs = super().get_form_kwargs()

        kwargs["assignment"] = self.campus_assignment

        return kwargs

    def get_context_data(self, **kwargs) -> dict:
        context = super().get_context_data(**kwargs)

        context["detail_url"] = reverse(
            "profiles:campus-assignment-detail",
            kwargs={"pk": self.campus_assignment.pk},
        )

        return context

    def save_assignment(
        self,
        form: BaseForm,
    ) -> StudentAssignCampus:
        data = form.cleaned_data

        return CampusAssignmentService.end_assignment(
            actor=self.request.user,
            assignment=self.campus_assignment,
            end_date=data["end_date"],
            reason=data["reason"] or None,
            expected_updated_at=data["expected_updated_at"],
        )

    def assignment_saved(
        self,
        assignment: StudentAssignCampus,
    ) -> HttpResponse:
        messages.success(
            self.request,
            "Campus placement ended successfully. "
            "The record remains available in the student's history.",
        )

        return super().assignment_saved(assignment)
    

class CampusArrivalView(CampusAssignmentTargetView):
    """
    Record or correct the actual arrival for an academic placement.

    The target placement is resolved from the URL, and all writes
    remain delegated to the domain service.
    """

    template_name = "profiles/campus_assignments/arrival.html"

    form_class = CampusArrivalCorrectionForm

    def test_func(self) -> bool:
        return (
            super().test_func()
            and AcademicPolicy.can_record_campus_arrival(
                self.request.user,
                self.campus_assignment,
            )
        )

    def get_form_kwargs(self) -> dict:
        kwargs = super().get_form_kwargs()

        kwargs["assignment"] = self.campus_assignment

        return kwargs

    def get_context_data(self, **kwargs) -> dict:
        context = super().get_context_data(**kwargs)

        assignment = self.campus_assignment

        context["title"] = (
            "Correct campus arrival"
            if assignment.campus_arrival_date is not None
            else "Record campus arrival"
        )

        context["detail_url"] = reverse(
            "profiles:campus-assignment-detail",
            kwargs={"pk": assignment.pk},
        )

        context["arrival_recorded"] = (
            assignment.campus_arrival_date is not None
        )

        return context

    def save_assignment(
        self,
        form: BaseForm,
    ) -> StudentAssignCampus:
        return CampusAssignmentService.record_arrival(
            actor=self.request.user,
            assignment=self.campus_assignment,
            **form.cleaned_data,
        )

    def assignment_saved(
        self,
        assignment: StudentAssignCampus,
    ) -> HttpResponse:
        messages.success(
            self.request,
            "Campus arrival information saved successfully.",
        )

        return super().assignment_saved(assignment)
    