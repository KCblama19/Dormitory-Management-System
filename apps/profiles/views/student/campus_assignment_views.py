from django.contrib.auth.mixins import LoginRequiredMixin, UserPassesTestMixin
from django.core.exceptions import PermissionDenied as HttpPermissionDenied
from django.db.models import QuerySet
from django.forms.forms import BaseForm
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect
from django.utils.functional import cached_property
from django.views.generic import DetailView, FormView, ListView

from apps.core.exceptions import ConflictError, NotFoundError, PermissionDenied, ValidationError
from apps.core.policies import AcademicPolicy
from apps.profiles.student.forms.campus_assignment_forms import (
    AssignStudentCampusForm,
    CampusEndDetailsForm,
    CampusTransferDetailsForm,
    RecordCampusArrivalForm,
)
from apps.profiles.student.models.campus_assignment import StudentAssignCampus
from apps.profiles.student.services.campus_assignment_service import CampusAssignmentService


class CampusAssignmentReadMixin(LoginRequiredMixin, UserPassesTestMixin):
    """Scope campus assignment reads to admins or the student's own records."""

    def test_func(self) -> bool:
        return AcademicPolicy.can_view_campus_assignment(self.request.user)

    def get_queryset(self) -> QuerySet[StudentAssignCampus]:
        actor = self.request.user
        assignments = StudentAssignCampus.objects.select_related(
            "student", "campus", "academic_year"
        )
        if AcademicPolicy.is_global_admin(actor):
            return assignments
        return assignments.filter(student__user_id=actor.pk)


class CampusAssignmentListView(CampusAssignmentReadMixin, ListView):
    """List campus assignments within the actor's read scope."""

    template_name = "profiles/campus_assignments/list.html"
    context_object_name = "campus_assignments"
    paginate_by = 25

    def get_queryset(self) -> QuerySet[StudentAssignCampus]:
        return super().get_queryset().order_by("-start_date", "-pk")


class CampusAssignmentDetailView(CampusAssignmentReadMixin, DetailView):
    """Read a campus placement within the actor's authorized queryset."""

    template_name = "profiles/campus_assignments/detail.html"
    context_object_name = "campus_assignment"

    def get_object(self, queryset=None) -> StudentAssignCampus:
        assignment = super().get_object(queryset)
        if not AcademicPolicy.can_view_campus_assignment(self.request.user, assignment):
            raise HttpPermissionDenied
        return assignment


class CampusAssignmentFormView(LoginRequiredMixin, UserPassesTestMixin, FormView):
    """Validate inputs and delegate academic writes to CampusAssignmentService."""

    template_name = "profiles/campus_assignments/form.html"

    def test_func(self) -> bool:
        return AcademicPolicy.is_global_admin(self.request.user)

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
                    form.add_error(field if field in form.fields else None, errors)
            else:
                form.add_error(None, exc.message)
            return self.form_invalid(form)

        return redirect("profiles:campus-assignment-detail", pk=assignment.pk)

    def save_assignment(self, form: BaseForm) -> StudentAssignCampus:
        """Run the concrete view's campus assignment operation."""
        raise NotImplementedError


class CampusAssignmentCreateView(CampusAssignmentFormView):
    """Assign a student to a campus for the selected academic year."""

    form_class = AssignStudentCampusForm
    extra_context = {"title": "Assign student to campus"}

    def test_func(self) -> bool:
        return AcademicPolicy.can_create_campus_assignment(self.request.user)

    def save_assignment(self, form: BaseForm) -> StudentAssignCampus:
        return CampusAssignmentService.assign_student(actor=self.request.user, **form.cleaned_data)


class CampusAssignmentTargetView(CampusAssignmentFormView):
    """Resolve the target assignment after the admin access check."""

    @cached_property
    def campus_assignment(self) -> StudentAssignCampus:
        assignments = StudentAssignCampus.objects.select_related("student", "academic_year")
        return get_object_or_404(assignments, pk=self.kwargs["pk"])

    def get_context_data(self, **kwargs) -> dict:
        context = super().get_context_data(**kwargs)
        context["campus_assignment"] = self.campus_assignment
        return context


class CampusAssignmentTransferView(CampusAssignmentTargetView):
    """Transfer the assignment specified by the URL."""

    form_class = CampusTransferDetailsForm
    extra_context = {"title": "Transfer campus assignment"}

    def test_func(self) -> bool:
        return super().test_func() and AcademicPolicy.can_transfer_campus_assignment(
            self.request.user, self.campus_assignment
        )

    def save_assignment(self, form: BaseForm) -> StudentAssignCampus:
        assignment = self.campus_assignment
        return CampusAssignmentService.transfer_student(
            actor=self.request.user,
            student=assignment.student,
            academic_year=assignment.academic_year,
            expected_assignment_id=assignment.pk,
            **form.cleaned_data,
        )


class CampusAssignmentEndView(CampusAssignmentTargetView):
    """End the assignment specified by the URL."""

    form_class = CampusEndDetailsForm
    extra_context = {"title": "End campus assignment"}

    def test_func(self) -> bool:
        return super().test_func() and AcademicPolicy.can_end_campus_assignment(
            self.request.user, self.campus_assignment
        )

    def save_assignment(self, form: BaseForm) -> StudentAssignCampus:
        return CampusAssignmentService.end_assignment(
            actor=self.request.user,
            assignment=self.campus_assignment,
            end_date=form.cleaned_data["end_date"],
            reason=form.cleaned_data["reason"] or None,
        )


class CampusArrivalView(CampusAssignmentTargetView):
    """Record or correct the actual arrival time for the selected assignment."""

    form_class = RecordCampusArrivalForm
    extra_context = {"title": "Record campus arrival"}

    def test_func(self) -> bool:
        return super().test_func() and AcademicPolicy.can_record_campus_arrival(
            self.request.user, self.campus_assignment
        )

    def get_initial(self) -> dict:
        return {"campus_arrival_date": self.campus_assignment.campus_arrival_date}

    def save_assignment(self, form: BaseForm) -> StudentAssignCampus:
        return CampusAssignmentService.record_arrival(
            actor=self.request.user, assignment=self.campus_assignment, **form.cleaned_data
        )
