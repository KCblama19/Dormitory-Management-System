from uuid import UUID

from django import forms
from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.core import signing
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db.models import Count, Exists, OuterRef, Q
from django.shortcuts import get_object_or_404, redirect
from django.utils.functional import cached_property
from django.views.generic import ListView

from apps.accommodations.models import Building
from apps.assignments.forms import TransferDestinationField
from apps.assignments.models import Assignment, TransferBatch, TransferRequest
from apps.assignments.presentation import BuildingChoiceField, student_search
from apps.assignments.selectors import assignments_visible_to, transfer_destination_beds
from apps.assignments.services.transfer_batch_service import (
    MAX_TRANSFER_PARTICIPANTS, TransferBatchService, batch_review_state,
)
from apps.assignments.views.views import AssignmentServiceFormView
from apps.core.forms import OperationForm
from apps.core.policies.transfer_policy import TransferPolicy
from apps.profiles.models import AcademicYear


class TransferBatchScheduleForm(OperationForm):
    move_date = forms.DateField(label="Planned move date", widget=forms.DateInput(attrs={"type": "date"}))
    reason = forms.CharField(label="Shared transfer reason", widget=forms.Textarea(attrs={"rows": 3}))
    method = forms.ChoiceField(choices=TransferBatch.Method.choices, initial=TransferBatch.Method.AUTOMATIC)
    destination_building = BuildingChoiceField(
        queryset=Building.objects.none(), required=False,
        label="Destination building filter", empty_label="All authorized buildings",
    )
    authorize_placement = forms.BooleanField(
        required=False, label="Authorize required institutional placement changes at physical completion",
    )
    placement_academic_year = forms.ModelChoiceField(
        queryset=AcademicYear.objects.filter(is_active=True).order_by("-start_date", "pk"),
        required=False, label="Destination campus academic year",
    )

    def __init__(self, *args, actor, **kwargs):
        super().__init__(*args, **kwargs)
        buildings = Building.objects.filter(is_active=True, campus__is_active=True,
                                             campus__university__is_active=True).select_related("campus")
        if not TransferPolicy.is_global_admin(actor):
            building = TransferPolicy.managed_building(actor)
            buildings = buildings.filter(pk=building.pk) if building else buildings.none()
            del self.fields["authorize_placement"], self.fields["placement_academic_year"]
            if building is None:
                self.fields["destination_building"].widget = forms.HiddenInput()
        self.fields["destination_building"].queryset = buildings


class TransferBatchBedsForm(OperationForm):
    def __init__(self, *args, sources, inventory, **kwargs):
        super().__init__(*args, **kwargs)
        self.sources = sources
        for source in sources:
            self.fields[f"bed_{source.pk}"] = TransferDestinationField(
                queryset=inventory[source.pk], label=f"Destination for {source.student.full_name}",
                empty_label="Choose an exact bed",
                widget=forms.Select(attrs={"class": "form-select"}),
            )

    def clean(self):
        values = super().clean()
        beds = {source.pk: values[f"bed_{source.pk}"] for source in self.sources if f"bed_{source.pk}" in values}
        if len({bed.pk for bed in beds.values()}) != len(beds):
            raise forms.ValidationError("Choose a different destination bed for each student.")
        values["beds"] = beds
        return values


def suggest_beds(sources, inventory, *, same_room=False):
    """Find distinct beds while keeping proposed roommates compatible."""
    beds_by_source = {source.pk: list(inventory[source.pk]) for source in sources}
    if same_room:
        shared_rooms = set.intersection(*[
            {bed.room_id for bed in beds} for beds in beds_by_source.values()
        ])
        for room_id in sorted(shared_rooms):
            suggestion = _distinct_beds(sources, {
                source_id: [bed for bed in beds if bed.room_id == room_id]
                for source_id, beds in beds_by_source.items()
            })
            if suggestion:
                return suggestion
        return {}
    return _distinct_beds(sources, beds_by_source)


def _distinct_beds(sources, beds_by_source):
    genders = {source.pk: source.student.gender.code for source in sources}
    owners = {}
    choices = {}

    def place(source_id, visited):
        for bed in beds_by_source[source_id]:
            if bed.pk in visited:
                continue
            if any(
                assigned.room_id == bed.room_id and genders[person] != genders[source_id]
                for person, assigned in choices.items()
            ):
                continue
            visited.add(bed.pk)
            owner = owners.get(bed.pk)
            if owner is None or place(owner, visited):
                choices[source_id] = bed
                owners[bed.pk] = source_id
                return True
        return False

    for source_id in sorted(beds_by_source, key=lambda source_id: len(beds_by_source[source_id])):
        if not place(source_id, set()):
            return {}
    return choices


class TransferBatchAccessMixin(LoginRequiredMixin):
    login_url = "accounts:login"

    def can_access(self):
        return TransferPolicy.can_start_bulk_transfer(self.request.user)

    def dispatch(self, request, *args, **kwargs):
        if request.user.is_authenticated and not self.can_access():
            raise PermissionDenied("You do not have access to administrative transfers.")
        return super().dispatch(request, *args, **kwargs)

    def visible_batches(self):
        transfers = TransferRequest.objects.filter(batch_id=OuterRef("pk"))
        batches = TransferBatch.objects.filter(
            Q(status__in=[TransferBatch.Status.PENDING, TransferBatch.Status.APPROVED, TransferBatch.Status.REJECTED])
            | Q(Exists(transfers), status=TransferBatch.Status.CONSENT_CLOSED),
        )
        if TransferPolicy.is_global_admin(self.request.user):
            return batches
        building = TransferPolicy.managed_building(self.request.user)
        outside = transfers.exclude(
            source_assignment__bed__room__floor__building=building,
            destination_bed__room__floor__building=building,
        )
        return batches.filter(Exists(transfers), ~Exists(outside))


class TransferBatchCreateView(TransferBatchAccessMixin, AssignmentServiceFormView):
    template_name = "assignments/transfer_batch_form.html"
    form_class = TransferBatchScheduleForm
    review_salt = "assignments.bulk-transfer-review"
    operation_title = "New bulk transfer"
    kind = TransferBatch.Kind.BULK
    service = TransferBatchService
    detail_route = "assignments:transfer-batch-detail"
    workflow_labels = ("Students", "Destination", "Review")
    student_group = False
    filter_fields = (
        ("source_building", "Building", "bed__room__floor__building_id",
         ("bed__room__floor__building__campus__name", "bed__room__floor__building__name"), "{} · {}"),
        ("source_floor", "Floor", "bed__room__floor_id",
         ("bed__room__floor__building__name", "bed__room__floor__floor_number"), "{} · Floor {}"),
        ("source_room", "Room", "bed__room_id",
         ("bed__room__floor__building__name", "bed__room__floor__floor_number", "bed__room__position"),
         "{} · Floor {} · Room {}"),
    )

    def get_form_kwargs(self):
        return {**super().get_form_kwargs(), "actor": self.request.user}

    def source_assignments(self):
        return assignments_visible_to(self.request.user)

    def operation_scope(self):
        return {}

    @cached_property
    def eligible(self):
        return self.source_assignments().filter(
            status=Assignment.Status.CHECKED_IN,
            student__admission_status="ACCEPTED", student__eligibility_status="ELIGIBLE",
            student__user__is_active=True, student__user__accountStatus="ACTIVE",
        ).exclude(
            review_status__in=[Assignment.ReviewStatus.PENDING, Assignment.ReviewStatus.REJECTED],
        ).exclude(
            pk__in=TransferRequest.objects.filter(status__in=TransferRequest.OPEN_STATUSES).values("source_assignment_id"),
        ).select_related("student__gender").order_by("student__student_id", "pk")

    @cached_property
    def search(self):
        return self.request.POST.get("q", "").strip()[:120]

    @cached_property
    def roster_filters(self):
        filters = []
        candidates = self.eligible
        for name, label, lookup, display, caption in self.filter_fields:
            selected = self.request.POST.get(name, "")
            if selected and not (selected.isascii() and selected.isdecimal() and len(selected) <= 18):
                selected = ""
            options = candidates.order_by(*display, lookup).values_list(lookup, *display).distinct()
            field = {"name": name, "label": label, "selected": selected,
                     "options": [(pk, caption.format(*parts)) for pk, *parts in options]}
            filters.append(field)
            if selected:
                candidates = candidates.filter(**{lookup: int(selected)})
        return filters, candidates.filter(student_search(self.search, "student__"))

    def roster(self, form):
        request = self.request
        existing = request.POST.getlist("sources")
        picked = request.POST.getlist("pick")
        if len(set(existing)) != len(existing) or len(set(picked)) != len(picked):
            form.add_error(None, "Each source assignment may be selected only once.")
        chosen = dict.fromkeys(existing + picked)
        if request.POST.get("remove"):
            chosen.pop(request.POST["remove"], None)
        if request.POST.get("action") == "add_filtered":
            chosen.update(dict.fromkeys(
                str(pk) for pk in self.roster_filters[1].values_list("pk", flat=True)[:MAX_TRANSFER_PARTICIPANTS + 1]
            ))
        if len(chosen) > MAX_TRANSFER_PARTICIPANTS:
            form.add_error(None, f"Select up to {MAX_TRANSFER_PARTICIPANTS} occupants.")
            chosen = dict.fromkeys(request.POST.getlist("sources")[:MAX_TRANSFER_PARTICIPANTS])
        source_ids = []
        for identifier in chosen:
            try:
                source_ids.append(UUID(identifier))
            except ValueError:
                form.add_error(None, "Some selected assignments are unavailable.")
                return []
        sources = self.eligible.in_bulk(source_ids)
        if len(sources) != len(source_ids):
            form.add_error(None, "Some selected assignments are unavailable. Review the current occupants.")
        return [sources[pk] for pk in source_ids if pk in sources]

    def render(self, form, *, step=1, sources=(), **context):
        steps = [
            {"label": label, "state": "completed" if index < step else "current" if index == step else "upcoming"}
            for index, label in enumerate(self.workflow_labels, start=1)
        ]
        filters, candidates = self.roster_filters
        page = None
        if step == 1:
            page = Paginator(candidates, 20).get_page(
                self.request.POST.get("page", self.request.POST.get("current_page", 1))
            )
        return self.render_to_response(self.get_context_data(
            form=form, current_step=step, steps=steps, sources=sources,
            filters=filters, page=page, q=self.search, operation_title=self.operation_title,
            student_group=self.student_group, roommate_move=self.kind == TransferBatch.Kind.GROUP,
            **context,
        ))

    def get(self, request, *args, **kwargs):
        return self.render(self.get_form())

    def form_invalid(self, form):
        return self.render(form, sources=getattr(self, "selected_sources", ()))

    def post(self, request, *args, **kwargs):
        form = self.get_form()
        self.selected_sources = sources = self.roster(form)
        action = request.POST.get("action")
        if action in (None, "find", "add_filtered", "edit_roster") or request.POST.get("page") or request.POST.get("remove"):
            return self.render(
                self.form_class(actor=request.user, initial={field.name: field.value() for field in form}),
                sources=sources, roster_errors=form.non_field_errors(),
            )
        if len(sources) < 2:
            form.add_error(None, "Select at least two occupants.")
        if not form.is_valid():
            return self.form_invalid(form)

        values = form.cleaned_data
        schedule = {
            "reason": values["reason"], "move_date": values["move_date"],
            "authorize_placement": values.get("authorize_placement", False),
            "placement_academic_year": values.get("placement_academic_year"),
        }
        year = schedule["placement_academic_year"]
        fingerprint = [
            str(request.user.pk), sorted(str(source.pk) for source in sources),
            schedule["move_date"].isoformat(), schedule["reason"], schedule["authorize_placement"],
            year.pk if year else None, values["method"], self.kind, self.operation_scope(),
        ]
        if action == "confirm":
            return self.confirm(form, fingerprint, schedule)

        inventory = self.inventory(sources, values)
        method = values["method"]
        if action == "recommend" and method != TransferBatch.Method.RECOMMENDED:
            form.add_error("method", "Choose Recommended to request a suggested mapping.")
            return self.destination_step(form, sources, inventory)
        if action == "recommend" or action == "review" and method == TransferBatch.Method.AUTOMATIC:
            beds = suggest_beds(sources, inventory, same_room=self.kind == TransferBatch.Kind.GROUP)
            if not beds:
                form.add_error(None, "No compatible set of available destination beds was found. Change the destination filter or choose beds manually.")
                return self.destination_step(form, sources, inventory)
            if action == "recommend":
                return self.destination_step(form, sources, inventory, suggested=beds)
        elif action == "review":
            beds_form = TransferBatchBedsForm(request.POST, sources=sources, inventory=inventory)
            if not beds_form.is_valid():
                return self.destination_step(form, sources, inventory, beds_form=beds_form)
            beds = beds_form.cleaned_data["beds"]
        else:
            return self.destination_step(form, sources, inventory)

        selection = {source_id: bed.pk for source_id, bed in beds.items()}
        return self.run_service(
            self.service.review, form, actor=request.user, selection=selection, kind=self.kind,
            **self.operation_scope(), **schedule,
            on_success=lambda plans: self.show_review(form, sources, beds, fingerprint, plans),
        )

    def inventory(self, sources, values):
        building = values["destination_building"]
        result = {}
        for source in sources:
            choices = transfer_destination_beds(self.request.user, source, values["move_date"])
            if building:
                choices = choices.for_building(building)
            result[source.pk] = choices
        return result

    def destination_step(self, form, sources, inventory, *, beds_form=None, suggested=None):
        if beds_form is None:
            initial = {f"bed_{pk}": bed.pk for pk, bed in (suggested or {}).items()}
            initial.update({
                f"bed_{source.pk}": self.request.POST[f"bed_{source.pk}"]
                for source in sources
                if suggested is None and f"bed_{source.pk}" in self.request.POST
            })
            beds_form = TransferBatchBedsForm(sources=sources, inventory=inventory, initial=initial)
        return self.render(form, step=2, sources=sources, beds_form=beds_form, suggested=bool(suggested))

    def show_review(self, form, sources, beds, fingerprint, plans):
        authorized = all(TransferPolicy.can_approve_transfer(
            self.request.user, source=source, destination_building=beds[source.pk].building,
        ) for source in sources)
        mapping = {str(pk): bed.pk for pk, bed in beds.items()}
        signature = signing.dumps([fingerprint, mapping, plans, authorized], salt=self.review_salt, compress=True)
        rows = [(source, beds[source.pk], bool(plans[str(source.pk)].get("change"))) for source in sources]
        return self.render(form, step=3, sources=sources, rows=rows,
                           signature=signature, authorized=authorized)

    def confirm(self, form, fingerprint, schedule):
        try:
            reviewed, mapping, plans, authorized = signing.loads(
                self.request.POST.get("review", ""), salt=self.review_salt, max_age=3600,
            )
        except signing.BadSignature:
            reviewed = None
        if reviewed != fingerprint:
            form.add_error(None, "The roster or schedule changed or the review expired. Review the batch again.")
            return self.form_invalid(form)
        return self.run_service(
            self.service.submit, form, actor=self.request.user, kind=self.kind,
            selection={UUID(pk): bed_id for pk, bed_id in mapping.items()},
            method=form.cleaned_data["method"], reviewed_plans=plans, authorize=authorized,
            on_success=lambda batch: redirect(self.detail_route, batch.pk),
            **self.operation_scope(), **schedule,
        )


class AdministrativeGroupTransferCreateView(TransferBatchCreateView):
    operation_title = "New roommate group transfer"
    kind = TransferBatch.Kind.GROUP
    workflow_labels = ("Group", "Accommodation", "Review")


class TransferBatchListView(TransferBatchAccessMixin, ListView):
    template_name = "assignments/transfer_batch_list.html"
    context_object_name = "batches"
    paginate_by = 20

    def get_queryset(self):
        return self.visible_batches().annotate(
            count=Count("transfers"),
            moved=Count("transfers", filter=Q(transfers__status=TransferRequest.Status.COMPLETED)),
        )


class TransferBatchDecisionForm(OperationForm):
    snapshot = forms.CharField(widget=forms.HiddenInput)
    approve = forms.TypedChoiceField(
        label="Decision", choices=(("", "Select a decision"), ("approve", "Authorize batch"), ("reject", "Reject batch")),
        coerce=lambda value: value == "approve",
    )


class TransferBatchDetailView(TransferBatchAccessMixin, AssignmentServiceFormView):
    template_name = "assignments/transfer_batch_detail.html"
    form_class = TransferBatchDecisionForm
    decision_salt = "assignments.bulk-transfer-decision"

    @cached_property
    def batch(self):
        return get_object_or_404(self.visible_batches(), pk=self.kwargs["batch_id"])

    @cached_property
    def transfers(self):
        return list(self.batch.transfers.select_related(
            "source_assignment__student", "source_assignment__bed__room__floor__building__campus",
            "destination_bed__room__floor__building__campus",
        ).order_by("source_assignment__student__student_id", "pk"))

    @cached_property
    def can_decide(self):
        return self.batch.status == TransferBatch.Status.PENDING and all(
            TransferPolicy.can_approve_transfer(
                self.request.user, source=transfer.source_assignment, destination_building=transfer.destination_bed.building,
            ) for transfer in self.transfers
        )

    def get_initial(self):
        if not self.can_decide:
            return {}
        return {"snapshot": signing.dumps(
            [str(self.request.user.pk), batch_review_state(self.batch, self.transfers)],
            salt=self.decision_salt, compress=True,
        )}

    def get_context_data(self, **kwargs):
        return super().get_context_data(
            batch=self.batch, transfers=self.transfers, can_decide=self.can_decide,
            moved=sum(transfer.status == TransferRequest.Status.COMPLETED for transfer in self.transfers), **kwargs,
        )

    def post(self, request, *args, **kwargs):
        if not self.can_decide:
            raise PermissionDenied("You cannot decide this transfer batch.")
        return super().post(request, *args, **kwargs)

    def form_valid(self, form):
        try:
            actor_id, reviewed = signing.loads(
                form.cleaned_data["snapshot"], salt=self.decision_salt, max_age=3600,
            )
        except signing.BadSignature:
            actor_id = None
        if actor_id != str(self.request.user.pk):
            form.add_error(None, "Reload the batch and review it again.")
            return self.form_invalid(form)

        def success(batch):
            messages.success(self.request, f"Transfer batch {batch.get_status_display().lower()}.")
            return redirect("assignments:transfer-batch-detail", batch.pk)

        return self.run_service(
            TransferBatchService.decide, form, actor=self.request.user, batch_id=self.batch.pk,
            approve=form.cleaned_data["approve"], reviewed=reviewed, on_success=success,
        )
