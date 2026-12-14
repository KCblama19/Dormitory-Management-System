from zoneinfo import ZoneInfo

from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin, UserPassesTestMixin
from django.core.exceptions import PermissionDenied as HttpPermissionDenied
from django.db.models import Count, Q, QuerySet
from django.forms.forms import BaseForm
from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import get_object_or_404, redirect
from django.utils.functional import cached_property
from django.views import View
from django.views.generic import DetailView, FormView, ListView, UpdateView
from django.core.paginator import Paginator
from django.urls import reverse
from django.utils import timezone
from django.shortcuts import render
from django.utils.decorators import method_decorator
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_variables

from apps.profiles.views.dialogs import ProfileFormDialogMixin
from apps.profiles.views.student.accommodation import profile_accommodation

from apps.profiles.provisioning.service import IdentityProvisioningService

from apps.core.exceptions import ConflictError, NotFoundError, PermissionDenied, ValidationError
from apps.core.policies import AcademicPolicy, StudentPolicy
from apps.profiles.student.forms.student_profile_forms import (
    AdminEditStudentProfileForm,
    ChangeStudentEligibilityForm,
    EditStudentProfileForm,
    StudentDirectoryFilterForm,
    ChangeStudentAccountStatusForm,
    DeleteStudentIdentityForm,
    StudentProvisioningForm,
)
from apps.accounts.models import User
from apps.profiles.student.models.student_models import Student
from apps.profiles.student.forms.academic_reference_forms import AcademicReferenceForm
from apps.profiles.student.services.academic_reference_service import academic_reference, update_academic_reference
from apps.profiles.student.services.student_service import StudentService

from apps.profiles.provisioning.views import (
    credential_management_context,
    render_credential_receipt,
)


ADMISSION_ACTIONS = {
    "accept": {
        "label": "Accept student",
        "target_status": "Accepted",
        "url_name": "profiles:student-accept",
        "button_class": "btn-primary",
        "modal_id": "studentAcceptAdmissionModal",
        "icon": "bi-check-circle",
        "description": (
            "Accept the student's university admission. "
            "Housing eligibility and account status remain unchanged."
        ),

    },
    "reject": {
        "label": "Reject student",
        "target_status": "Rejected",
        "url_name": "profiles:student-reject",
        "button_class": "btn-danger",
        "modal_id": "studentRejectAdmissionModal",
        "icon": "bi-x-circle",
        "description": (
            "Reject the pending admission. The student's institutional "
            "records will be retained. Direct acceptance is not permitted "
            "after rejection."
        ),
    },
    "withdraw": {
        "label": "Withdraw student",
        "target_status": "Withdrawn",
        "url_name": "profiles:student-withdraw",
        "modal_id": "studentWithdrawAdmissionModal",
        "icon": "bi-person-dash",
        "button_class": "btn-danger",
        "description": (
            "Withdraw the student's admission. Existing records are "
            "retained, and accommodation assignments may require an "
            "eligibility review. Withdrawal does not automatically "
            "terminate an accommodation assignment."
        ),
    },
}

ACCOUNT_ACTIONS = {
    "activate-account": {
        "label": "Activate account",
        "url_name": "profiles:student-activate-account",
        "modal_id": "studentActivateAccountModal",
        "icon": "bi-unlock",
        "target_status": "Active",
        "button_class": "btn-primary",
        "trigger_class": "btn-outline-primary",
        "description": (
            "Enable authentication for this student account. "
            "The student must still complete account claiming "
            "and use valid credentials before signing in."
        ),
    },
    "deactivate-account": {
        "label": "Lock account",
        "url_name": "profiles:student-deactivate-account",
        "modal_id": "studentLockAccountModal",
        "icon": "bi-lock",
        "target_status": "Locked",
        "button_class": "btn-danger",
        "trigger_class": "btn-outline-secondary",
        "description": (
            "Restrict authentication for this account. "
            "The student's credentials and institutional "
            "records will be retained."
        ),
    },
    "suspend-account": {
        "label": "Suspend account",
        "url_name": "profiles:student-suspend-account",
        "modal_id": "studentSuspendAccountModal",
        "icon": "bi-slash-circle",
        "target_status": "Suspended",
        "button_class": "btn-danger",
        "trigger_class": "btn-outline-danger",
        "description": (
            "Suspend authentication for this student account. "
            "Only the restoration operation can lift suspension. "
            "Existing accommodation records will be retained."
        ),
    },
    "restore-account": {
        "label": "Restore account",
        "url_name": "profiles:student-restore-account",
        "modal_id": "studentRestoreAccountModal",
        "icon": "bi-arrow-counterclockwise",
        "target_status": "Active",
        "button_class": "btn-primary",
        "trigger_class": "btn-outline-primary",
        "description": (
            "Lift the administrative suspension and enable "
            "authentication. Account claiming and credential "
            "requirements remain unchanged."
        ),
    },
}

class StudentAdminMixin(LoginRequiredMixin, UserPassesTestMixin):
    """Limit administrative student pages to active global admins."""

    def test_func(self) -> bool:
        return StudentPolicy.is_global_admin(self.request.user)


class StudentListView(StudentAdminMixin, ListView):
    """Display a searchable and filterable student directory."""

    template_name = "profiles/students/list.html"
    context_object_name = "students"
    paginate_by = 25

    @cached_property
    def filter_form(self) -> StudentDirectoryFilterForm:
        """Validate the filter parameters once per request."""

        return StudentDirectoryFilterForm(self.request.GET)

    def get_queryset(self) -> QuerySet[Student]:
        """Apply validated filters before paginating the results."""

        students = Student.objects.with_directory_context()

        # Invalid filter input must not silently expose an
        # unfiltered directory or produce unexpected results.
        if not self.filter_form.is_valid():
            return students.none()

        filters = self.filter_form.cleaned_data

        if filters["q"]:
            students = students.search(
                filters["q"],
                include_username=False,
            )

        if filters["placement"]:
            students = students.filter(directory_building__isnull=filters["placement"] == "missing")

        if filters["admission_status"]:
            students = students.filter(
                admission_status=filters["admission_status"],
            )

        if filters["eligibility_status"]:
            students = students.filter(
                eligibility_status=filters["eligibility_status"],
            )

        if filters["account_status"]:
            students = students.filter(
                user__accountStatus=filters["account_status"],
            )

        if filters["claim_status"]:
            students = students.filter(
                user__is_claimed=(
                    filters["claim_status"] == "claimed"
                ),
            )

        return students.order_by(
            "last_name",
            "first_name",
            "pk",
        )

    def get_context_data(self, **kwargs) -> dict:

        context = super().get_context_data(**kwargs)

        context["filter_form"] = self.filter_form
        context["can_edit_students"] = StudentPolicy.can_manage_student(self.request.user, None)

        context["search_term"] = (
            self.filter_form.cleaned_data.get("q", "")
            if self.filter_form.is_valid()
            else ""
        )

        context["has_filters"] = any(
            self.request.GET.get(field_name, "").strip()
            for field_name in self.filter_form.fields
        )

        # These are institution-wide summary metrics, not counts
        # limited to the current search or pagination results.
        # All three are calculated in a single aggregate query.
        context["student_summary"] = Student.objects.aggregate(
            total=Count("pk"),
            eligible=Count(
                "pk",
                filter=Q(
                    eligibility_status=Student.EligibilityStatus.ELIGIBLE,
                ),
            ),
            pending_eligibility=Count(
                "pk",
                filter=Q(
                    eligibility_status=Student.EligibilityStatus.PENDING,
                ),
            ),
        )

        return context


class StudentObjectMixin(LoginRequiredMixin):
    """Scope profile lookups before the view loads a student record."""

    def get_queryset(self) -> QuerySet[Student]:
        actor = self.request.user
        students = Student.objects.with_user()
        if StudentPolicy.is_global_admin(actor):
            return students
        if StudentPolicy.is_student_account(actor):
            return students.filter(user_id=actor.pk)
        raise HttpPermissionDenied


class StudentSelfView(StudentObjectMixin, View):
    """Redirect a student to their profile without exposing lookup controls."""

    def get(self, request: HttpRequest) -> HttpResponse:
        if not StudentPolicy.is_student_account(request.user):
            raise HttpPermissionDenied

        student = get_object_or_404(self.get_queryset())
        return redirect("profiles:student-detail", pk=student.pk)


class StudentDetailView(StudentObjectMixin, DetailView):
    """Display a profile to its owner or to a global admin."""

    template_name = "profiles/students/detail.html"
    context_object_name = "student"

    def get_object(self, queryset=None) -> Student:
        student = super().get_object(queryset)
        if not StudentPolicy.can_view_student(self.request.user, student):
            raise HttpPermissionDenied
        return student
    
    def get_enrollment_records(self) -> QuerySet:
        """
        Return the selected student's complete academic record.

        Include current and historical enrollments regardless of
        their status or the availability of their academic program.
        """

        return (
            self.object.enrollments
            .select_related(
                "program",
                "academic_year",
            )
            .order_by(
                "-academic_year__start_date",
                "-start_date",
                "-pk",
            )
        )
    
    def get_campus_records(self) -> QuerySet:
        """
        Return the student's complete academic campus placement history.

        Include ended and transferred placements because they remain
        part of the student's institutional record.
        """

        return (
            self.object.campus_assignments
            .select_related(
                "campus",
                "academic_year",
            )
            .order_by(
                "-academic_year__start_date",
                "-start_date",
                "-pk",
            )
        )
    
    
    def get_profile_readiness(
        self,
        *,
        current_campus_assignment,
        current_building_placement,
    ) -> dict:
        """
        Summarize the student's current institutional profile.

        These checks describe profile completeness and administrative
        standing. They are not booking or allocation authorization.

        The accommodation services remain responsible for evaluating
        dates, inventory, existing commitments and building policies.
        """

        student = self.object
        account = student.user

        checks = [
            {
                "key": "account",
                "label": "Active student account",
                "passed": (
                    account.account_type == User.AccountType.STUDENT
                    and account.accountStatus == User.AccountStatus.ACTIVE
                    and account.is_active
                ),
                "description": (
                    "The associated student account must be "
                    "administratively active."
                ),
            },
            {
                "key": "admission",
                "label": "Accepted admission",
                "passed": (
                    student.admission_status
                    == Student.AdmissionStatus.ACCEPTED
                ),
                "description": (
                    "The university must have accepted the student."
                ),
            },
            {
                "key": "eligibility",
                "label": "Housing eligibility",
                "passed": (
                    student.eligibility_status
                    == Student.EligibilityStatus.ELIGIBLE
                ),
                "description": (
                    "The student must be marked eligible "
                    "for accommodation."
                ),
            },
            {
                "key": "building",
                "label": "Designated building",
                "passed": current_building_placement is not None,
                "description": "A building placement covers the current date.",
            },
            {
                "key": "campus",
                "label": "Current campus placement",
                "passed": current_campus_assignment is not None,
                "description": (
                    "A campus placement covers the current date."
                ),
            },
        ]

        passed_count = sum(
            check["passed"] for check in checks
        )

        total_count = len(checks)

        return {
            "checks": checks,
            "passed_count": passed_count,
            "total_count": total_count,
            "percentage": round(
                passed_count / total_count * 100
            ),
            "all_satisfied": passed_count == total_count,
        }

        
    def get_context_data(self, **kwargs) -> dict:
        """Prepare authorized profile and academic information."""

        context = super().get_context_data(**kwargs)

        actor = self.request.user
        
        context["can_create_enrollment"] = (
            AcademicPolicy.can_create_enrollment(actor)
        )
        
        context["can_create_campus_assignment"] = (
            AcademicPolicy.can_create_campus_assignment(actor)
        )
        
        context["can_correct_enrollments"] = (
            AcademicPolicy.is_global_admin(actor)
        )

        context["can_manage_student"] = (
            StudentPolicy.can_manage_student(
                actor,
                self.object,
            )
        )

        context["can_edit_student"] = (
            context["can_manage_student"]
            or StudentPolicy.can_update_own_profile(
                actor,
                self.object,
            )
        )
        # Load effective institutional relationships once so that
        # profile rendering and readiness reuse the same records.
        context["current_enrollment"] = (
            self.object.current_enrollment
        )
        context["academic_reference"] = academic_reference(self.object)

        context["current_campus_assignment"] = (
            self.object.current_campus_assignment
        )

        context["current_building_placement"] = (
            self.object.current_building_placement
        )
        campus_placement = context["current_campus_assignment"]
        if campus_placement and not context["current_building_placement"]:
            today = timezone.localdate(timezone=ZoneInfo(campus_placement.campus.timezone))
            context["scheduled_designation"] = campus_placement.building_placements.filter(
                start_date__gt=today, building__campus_id=campus_placement.campus_id,
            ).select_related("building").order_by("start_date", "pk").first()
        context["accommodation"] = profile_accommodation(
            actor, self.object, context["current_building_placement"],
        )

        # Use an independent page parameter because the profile
        # will later contain a separately paginated campus history.
        enrollment_paginator = Paginator(
            self.get_enrollment_records(),
            per_page=10,
        )

        context["enrollment_page"] = (
            enrollment_paginator.get_page(
                self.request.GET.get("enrollment_page", 1),
            )
        )
        
        campus_paginator = Paginator(
            self.get_campus_records(),
            per_page=10,
        )

        context["campus_page"] = campus_paginator.get_page(
            self.request.GET.get("campus_page", 1),
        )
        
        context["admission_actions"] = []

        if context["can_manage_student"]:

            context["admission_actions"] = [
                {
                    "key": action,
                    **operation,
                }
                for action, operation in ADMISSION_ACTIONS.items()
                if StudentService.can_transition_admission(
                    student=self.object,
                    action=action,
                )
            ]
            
        context["can_set_eligibility"] = (
            StudentPolicy.can_set_eligibility(
                actor,
                self.object,
            )
        )

        if context["can_set_eligibility"]:
            context["eligibility_form"] = (
                ChangeStudentEligibilityForm(
                    initial={
                        "eligibility_status": (
                            self.object.eligibility_status
                        ),
                        "expected_eligibility_status": (
                            self.object.eligibility_status
                        ),
                    },
                )
            )
        
        context["account_actions"] = []

        if context["can_manage_student"]:
            context["account_actions"] = [
                {
                    "key": action,
                    **operation,
                }
                for action, operation in ACCOUNT_ACTIONS.items()
                if StudentService.can_transition_account(
                    account=self.object.user,
                    action=action,
                )
            ]
            
        context["can_delete_student"] = (
            StudentPolicy.can_delete_student(
                actor,
                self.object,
            )
        )

        if context["can_delete_student"]:

            context["deletion_blockers"] = (
                StudentService.get_deletion_blockers(
                    student=self.object,
                    account=self.object.user,
                )
            )

            context["deletion_form"] = DeleteStudentIdentityForm()
        
        readiness = self.get_profile_readiness(
            current_campus_assignment=(
                context["current_campus_assignment"]
            ),
            current_building_placement=(
                context["current_building_placement"]
            ),
        )
        review_links = {
            "account": (
                "#account-information",
                "View account information",
            ),
            "campus": (
                "#campus-information",
                "View campus placement information",
            ),
            "building": (
                "#campus-information",
                "View building designation",
            ),
        }
        if context["can_manage_student"]:
            review_links["account"] = ("#account-management", "Review account status")
            review_links["admission"] = ("#admission-management", "Review admission")
        if context["can_set_eligibility"]:
            review_links["eligibility"] = (
                "#eligibility-management",
                "Review housing eligibility",
            )
        if (
            context["can_create_campus_assignment"]
            and context["current_campus_assignment"]
            and not context["current_building_placement"]
        ):
            review_links["building"] = (
                reverse(
                    "profiles:student-building-placements",
                    args=[self.object.pk],
                ),
                "Review building designation" if context.get("scheduled_designation") else "Designate building",
            )
        if (
            context["can_create_campus_assignment"]
            and not context["current_campus_assignment"]
        ):
            review_links["campus"] = (
                reverse(
                    "profiles:student-campus-assignment-create",
                    args=[self.object.pk],
                ),
                "Assign campus",
            )

        for check in readiness["checks"]:
            if not check["passed"] and check["key"] in review_links:
                check["review_url"], check["review_label"] = review_links[check["key"]]

        context["profile_readiness"] = readiness
        context["credential_reissue"] = (
            credential_management_context(
                actor=self.request.user,
                profile=self.object,
            )
        )    
        return context

class StudentFormMixin:
    """Translate service outcomes into form errors or a profile redirect."""

    template_name = "profiles/students/form.html"

    def form_valid(self, form: BaseForm) -> HttpResponse:
        try:
            student = self.save_student(form)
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

        if self.dialog_origin:
            return redirect(self.dialog_origin)
        return redirect("profiles:student-detail", pk=student.pk)

    def save_student(self, form: BaseForm) -> Student:
        """Persist the operation represented by the validated form."""
        raise NotImplementedError


@method_decorator(never_cache, name="dispatch")
class StudentCreateView(ProfileFormDialogMixin, StudentAdminMixin, FormView):
    """Provision a complete student identity through one web form."""

    dialog_directory = "profiles:student-list"
    dialog_size = "student"
    template_name = "profiles/students/provision.html"
    form_class = StudentProvisioningForm

    extra_context = {
        "title": "Add student",
    }

    def test_func(self) -> bool:
        return StudentPolicy.can_create_student(
            self.request.user,
        )

    @sensitive_variables()
    def form_valid(self, form: BaseForm) -> HttpResponse:
        """
        Create the identity and display its temporary credential.

        The plaintext password exists only in this response workflow.
        It is not stored in the session, messages or redirect URL.
        """

        try:
            result = IdentityProvisioningService.provision_student(
                actor=self.request.user,
                **form.cleaned_data,
            )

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

        return render_credential_receipt(self.request, result=result)



class StudentUpdateView(
    ProfileFormDialogMixin,
    StudentObjectMixin,
    StudentFormMixin,
    UpdateView,
):
    """Edit the permitted fields of an authorized student profile."""

    dialog_directory = "profiles:student-list"
    dialog_size = "student"
    dialog_detail = "profiles:student-detail"
    template_name = "profiles/students/edit.html"
    form_class = EditStudentProfileForm

    def get_object(self, queryset=None) -> Student:
        student = super().get_object(queryset)
        actor = self.request.user

        if not (
            StudentPolicy.can_update_own_profile(actor, student)
            or StudentPolicy.can_manage_student(actor, student)
        ):
            raise HttpPermissionDenied

        return student

    def get_form_class(self):
        """Choose the editable field set using the existing policy."""

        if StudentPolicy.can_change_nationality(
            self.request.user,
            self.object,
        ):
            return AdminEditStudentProfileForm

        return EditStudentProfileForm

    def get_context_data(self, **kwargs) -> dict:
        context = super().get_context_data(**kwargs)

        context["student"] = self.object

        context["can_manage_student"] = (
            StudentPolicy.can_manage_student(
                self.request.user,
                self.object,
            )
        )

        context["can_change_nationality"] = (
            StudentPolicy.can_change_nationality(
                self.request.user,
                self.object,
            )
        )

        context["title"] = (
            "Edit student profile"
            if context["can_manage_student"]
            else "Edit my profile"
        )

        return context

    def save_student(self, form: BaseForm) -> Student:
        """Persist validated profile changes through the domain service."""

        student = StudentService.update_profile(
            actor=self.request.user,
            student=self.object,
            **form.cleaned_data,
        )

        messages.success(
            self.request,
            "Student profile updated successfully.",
        )

        return student



class StudentEligibilityView(StudentAdminMixin, View):
    """Process an administrative eligibility decision from the profile."""

    @cached_property
    def student(self) -> Student:
        """Resolve the target after the administrator access check."""

        return get_object_or_404(
            Student.objects.with_user(),
            pk=self.kwargs["pk"],
        )

    def test_func(self) -> bool:
        return (
            super().test_func()
            and StudentPolicy.can_set_eligibility(
                self.request.user,
                self.student,
            )
        )

    def redirect_to_profile(self) -> HttpResponse:
        """
        Return to the eligibility section of the same profile.

        Preserve any existing history pagination parameters.
        The destination is always generated from an internal route.
        """

        profile_url = reverse(
            "profiles:student-detail",
            kwargs={"pk": self.student.pk},
        )

        query_string = self.request.GET.urlencode()

        if query_string:
            profile_url = f"{profile_url}?{query_string}"

        return redirect(
            f"{profile_url}#eligibility-management",
        )

    def get(self, request: HttpRequest, pk: int) -> HttpResponse:
        """Keep old links functional without presenting another form page."""

        return self.redirect_to_profile()

    def post(self, request: HttpRequest, pk: int) -> HttpResponse:
        """Validate and execute the submitted eligibility decision."""

        form = ChangeStudentEligibilityForm(request.POST)

        if not form.is_valid():

            # This modal contains a small selection form. Report
            # invalid input through workspace feedback and reload
            # the profile with the latest eligibility information.
            for errors in form.errors.values():
                for error in errors:
                    messages.error(request, error)

            return self.redirect_to_profile()

        try:
            student = StudentService.set_eligibility(
                actor=request.user,
                student=self.student,
                **form.cleaned_data,
            )

        except PermissionDenied as exc:
            raise HttpPermissionDenied(exc.message) from exc

        except NotFoundError as exc:
            raise Http404(exc.message) from exc

        except (ConflictError, ValidationError) as exc:
            messages.error(request, str(exc.message))

        else:
            messages.success(
                request,
                (
                    "Housing eligibility saved: "
                    f"{student.get_eligibility_status_display()}."
                ),
            )

        return self.redirect_to_profile()



class StudentStatusView(StudentAdminMixin, View):
    """Execute an authorized admission or account operation."""

    action: str = ""

    operations = {
        "accept": (
            StudentService.accept_student,
            "Student accepted.",
        ),
        "reject": (
            StudentService.reject_student,
            "Student rejected.",
        ),
        "withdraw": (
            StudentService.withdraw_student,
            "Student withdrawn.",
        ),
        "activate-account": (
            StudentService.activate_account,
            "Student account activated.",
        ),
        "deactivate-account": (
            StudentService.deactivate_account,
            "Student account locked.",
        ),
        "suspend-account": (
            StudentService.suspend_account,
            "Student account suspended.",
        ),
        "restore-account": (
            StudentService.restore_account,
            "Student account restored.",
        ),
    }

    def redirect_to_profile(self, student: Student) -> HttpResponse:
        """Return account operations to their originating profile section."""

        profile_url = reverse(
            "profiles:student-detail",
            kwargs={"pk": student.pk},
        )

        if self.action in ACCOUNT_ACTIONS:
            query_string = self.request.GET.urlencode()

            if query_string:
                profile_url = f"{profile_url}?{query_string}"

            profile_url += "#account-management"

        return redirect(profile_url)

    def post(self, request: HttpRequest, pk: int) -> HttpResponse:

        student = get_object_or_404(Student, pk=pk)

        configured_operation = self.operations.get(self.action)

        if configured_operation is None:
            raise Http404("Unknown student operation.")

        operation, success_message = configured_operation
        operation_kwargs = {}

        if self.action in ACCOUNT_ACTIONS:
            form = ChangeStudentAccountStatusForm(request.POST)

            if not form.is_valid():

                for errors in form.errors.values():
                    for error in errors:
                        messages.error(request, error)

                return self.redirect_to_profile(student)

            operation_kwargs = form.cleaned_data

        try:
            operation(
                actor=request.user,
                student=student,
                **operation_kwargs,
            )

        except PermissionDenied as exc:
            raise HttpPermissionDenied(exc.message) from exc

        except NotFoundError as exc:
            raise Http404(exc.message) from exc

        except (ConflictError, ValidationError) as exc:
            messages.error(request, str(exc.message))

        else:
            messages.success(request, success_message)

        return self.redirect_to_profile(student)


class StudentAdmissionConfirmationView(
    StudentAdminMixin,
    DetailView,
):
    """Present an admission decision without modifying the student."""

    template_name = "profiles/students/admission_confirmation.html"
    context_object_name = "student"
    http_method_names = ["get", "head", "options"]

    def get_queryset(self) -> QuerySet[Student]:
        return Student.objects.with_user()

    def get_context_data(self, **kwargs) -> dict:

        context = super().get_context_data(**kwargs)

        action = self.kwargs["action"]
        operation = ADMISSION_ACTIONS.get(action)

        if operation is None:
            raise Http404("Unknown admission operation.")

        context["operation"] = operation

        context["action_allowed"] = (
            StudentService.can_transition_admission(
                student=self.object,
                action=action,
            )
        )

        return context
    
class StudentAcademicReferenceView(StudentAdminMixin, FormView):
    template_name = "profiles/students/academic_reference_form.html"
    form_class = AcademicReferenceForm

    @cached_property
    def student(self):
        return get_object_or_404(Student, pk=self.kwargs["pk"])

    def get_form_kwargs(self):
        return {
            **super().get_form_kwargs(),
            "student": self.student,
            "reference": academic_reference(self.student),
        }

    def get_context_data(self, **kwargs):
        return super().get_context_data(student=self.student, **kwargs)

    def form_valid(self, form):
        try:
            update_academic_reference(
                actor=self.request.user, student=self.student, values=form.reference_values(),
                expected_version=form.cleaned_data["version"],
            )
        except PermissionDenied as exc:
            raise HttpPermissionDenied from exc
        except NotFoundError as exc:
            raise Http404 from exc
        except (ConflictError, ValidationError) as exc:
            if isinstance(exc.message, dict):
                for field, errors in exc.message.items():
                    form.add_error(field if field in form.fields else None, errors)
            else:
                form.add_error(None, exc.message)
            return self.form_invalid(form)
        messages.success(self.request, "Academic information saved.")
        return redirect(reverse("profiles:student-detail", args=[self.student.pk]) + "#academic-information")


class StudentDeleteView(StudentAdminMixin, View):
    """Process a protected identity deletion from the student profile."""

    http_method_names = ["post", "options"]

    def post(self, request: HttpRequest, pk: int) -> HttpResponse:
        student = get_object_or_404(
            Student.objects.with_user(),
            pk=pk,
        )

        if not StudentPolicy.can_delete_student(request.user, student):
            raise HttpPermissionDenied

        profile_url = reverse(
            "profiles:student-detail",
            kwargs={"pk": student.pk},
        )

        failure_url = f"{profile_url}#identity-removal"

        form = DeleteStudentIdentityForm(request.POST)

        if not form.is_valid():
            for errors in form.errors.values():
                for error in errors:
                    messages.error(request, error)

            return redirect(failure_url)

        # Preserve these values for feedback because Django clears
        # the model instance's primary key after successful deletion.
        student_name = student.full_name
        student_id = student.student_id

        try:
            StudentService.delete_student(
                actor=request.user,
                student=student,
                **form.cleaned_data,
            )

        except PermissionDenied as exc:
            raise HttpPermissionDenied(exc.message) from exc

        except NotFoundError as exc:
            raise Http404(exc.message) from exc

        except (ConflictError, ValidationError) as exc:
            messages.error(request, str(exc.message))
            return redirect(failure_url)

        messages.success(
            request,
            f"Student identity {student_name} ({student_id}) deleted.",
        )

        # The profile no longer exists, so return to the directory.
        return redirect("profiles:student-list")
