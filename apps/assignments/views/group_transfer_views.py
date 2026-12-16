from django import forms
from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.core import signing
from django.core.exceptions import PermissionDenied
from django.db.models import Exists, OuterRef, Q
from django.shortcuts import get_object_or_404, redirect
from django.utils.functional import cached_property
from django.views.generic import TemplateView

from apps.assignments.models import Assignment, TransferBatch, TransferConsent, TransferRequest
from apps.assignments.selectors import assignments_with_hierarchy
from apps.assignments.services.group_transfer_service import StudentGroupTransferService
from apps.assignments.services.transfer_batch_service import consent_digest, consent_review_state
from apps.assignments.views.transfer_batch_views import AdministrativeGroupTransferCreateView
from apps.assignments.views.views import AssignmentServiceFormView
from apps.bookings.models.roommates_models import RoommateGroup
from apps.core.forms import OperationForm
from apps.core.policies.transfer_policy import TransferPolicy


def student_transfer_batches(actor):
    invitations = TransferConsent.objects.filter(batch_id=OuterRef("pk"), source__student__user=actor)
    return TransferBatch.objects.filter(roommate_group__isnull=False).filter(Exists(invitations)).select_related("roommate_group")


class StudentGroupAccessMixin(LoginRequiredMixin):
    login_url = "accounts:login"

    def dispatch(self, request, *args, **kwargs):
        if request.user.is_authenticated and not TransferPolicy.is_student_account(request.user):
            raise PermissionDenied("Roommate consent is available to active students.")
        return super().dispatch(request, *args, **kwargs)


class StudentGroupTransferListView(StudentGroupAccessMixin, TemplateView):
    template_name = "assignments/student_group_transfer_list.html"

    def get_context_data(self, **kwargs):
        return super().get_context_data(
            groups=RoommateGroup.objects.filter(organizer__user=self.request.user).order_by("name", "pk"),
            batches=student_transfer_batches(self.request.user), **kwargs,
        )


class StudentGroupTransferCreateView(AdministrativeGroupTransferCreateView):
    operation_title = "Request a roommate group transfer"
    student_group = True
    detail_route = "assignments:student-group-transfer-detail"
    filter_fields = ()
    review_salt = "assignments.student-group-transfer-review"
    service = StudentGroupTransferService

    def can_access(self):
        return TransferPolicy.is_student_account(self.request.user)

    @cached_property
    def group(self):
        return get_object_or_404(RoommateGroup, pk=self.kwargs["group_id"], organizer__user=self.request.user)

    def operation_scope(self):
        return {"group_id": self.group.pk}

    def source_assignments(self):
        current_buildings = Assignment.objects.filter(
            student__user=self.request.user, status=Assignment.Status.CHECKED_IN,
        ).values("bed__room__floor__building_id")
        group_members = self.group.memberships.values("student_id")
        return assignments_with_hierarchy().filter(
            Q(student_id=self.group.organizer_id) | Q(student_id__in=group_members),
            bed__room__floor__building_id__in=current_buildings,
        )

    def get_context_data(self, **kwargs):
        return super().get_context_data(roommate_group=self.group, **kwargs)


class TransferConsentForm(OperationForm):
    snapshot = forms.CharField(widget=forms.HiddenInput)
    decision = forms.ChoiceField(choices=(("accept", "Accept"), ("decline", "Decline"), ("withdraw", "Withdraw")))


class StudentGroupTransferDetailView(StudentGroupAccessMixin, AssignmentServiceFormView):
    form_class = TransferConsentForm
    template_name = "assignments/student_group_transfer_detail.html"
    consent_salt = "assignments.group-transfer-consent"

    @cached_property
    def batch(self):
        return get_object_or_404(student_transfer_batches(self.request.user), pk=self.kwargs["batch_id"])

    @cached_property
    def consents(self):
        return list(self.batch.consents.select_related(
            "source__student", "source__bed__room__floor__building__campus",
            "bed__room__floor__building__campus",
        ).order_by("source__student__student_id", "pk"))

    @cached_property
    def own(self):
        return next(consent for consent in self.consents if consent.source.student.user_id == self.request.user.pk)

    def get_initial(self):
        return {"snapshot": signing.dumps(
            [str(self.request.user.pk), consent_review_state(self.batch, self.consents)],
            salt=self.consent_salt, compress=True,
        )}

    def get_context_data(self, **kwargs):
        outcomes = {
            transfer.source_assignment_id: transfer
            for transfer in self.batch.transfers.order_by("source_assignment_id")
        }
        consent_open = self.batch.status in (TransferBatch.Status.AWAITING_CONSENT, TransferBatch.Status.PENDING)
        material = consent_digest(consent_review_state(self.batch, self.consents))
        accepted = {
            consent.pk for consent in self.consents
            if consent.status == TransferConsent.Status.ACCEPTED and consent.review_digest == material
        }
        return super().get_context_data(
            batch=self.batch, own=self.own, rows=[(consent, outcomes.get(consent.source_id)) for consent in self.consents],
            can_respond=consent_open and self.own.status == TransferConsent.Status.PENDING,
            can_withdraw=consent_open and self.own.status == TransferConsent.Status.ACCEPTED,
            accepted=len(accepted), accepted_ids=accepted,
            moved=sum(transfer.status == TransferRequest.Status.COMPLETED for transfer in outcomes.values()),
            **kwargs,
        )

    def form_valid(self, form):
        try:
            actor_id, reviewed = signing.loads(
                form.cleaned_data["snapshot"], salt=self.consent_salt, max_age=3600,
            )
        except signing.BadSignature:
            actor_id = None
        if actor_id != str(self.request.user.pk):
            form.add_error(None, "Open the group invitation and review the exact destinations again.")
            return self.form_invalid(form)

        def success(batch):
            messages.success(self.request, "Your roommate transfer response was recorded.")
            return redirect("assignments:student-group-transfer-detail", batch.pk)

        return self.run_service(
            StudentGroupTransferService.respond, form, actor=self.request.user, batch_id=self.batch.pk,
            reviewed=reviewed, decision=form.cleaned_data["decision"], on_success=success,
        )
