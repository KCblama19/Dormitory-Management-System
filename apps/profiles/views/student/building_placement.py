from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_http_methods

from apps.accommodations.location_forms import (
    ScopedCampusChoiceField, bind_campus_building, campus_choices_for, validate_campus_building,
)
from apps.accommodations.models import Building, Campus
from apps.accommodations.presentation import hierarchy_choice_labels
from apps.assignments.models import Assignment
from apps.assignments.services.commitment_queries import active_housing_assignments, placement_commitments
from apps.assignments.lifecycle import local_date
from apps.core.exceptions import ConflictError, ValidationError
from apps.core.forms import StyledFormMixin
from apps.core.policies import AcademicPolicy
from apps.profiles.models import Student, StudentBuildingPlacement
from apps.profiles.student.forms.student_profile_forms import INITIAL_BUILDING_DESIGNATION_REASON
from apps.profiles.student.services.building_placement_service import BuildingPlacementService


class BuildingDecisionForm(StyledFormMixin, forms.Form):
    action = forms.ChoiceField(choices=[("create", "Designate"), ("change", "Change"), ("end", "End")])
    placement = forms.ModelChoiceField(queryset=StudentBuildingPlacement.objects.none(), required=False, empty_label="Select an existing placement")
    campus = ScopedCampusChoiceField(queryset=Campus.objects.none(), required=False, empty_label="Select a campus")
    building = forms.ModelChoiceField(queryset=Building.objects.none(), required=False, empty_label="Select a building")
    effective_date = forms.DateField(widget=forms.DateInput(attrs={"type": "date"}))
    reason = forms.CharField(max_length=255)

    def clean(self):
        data = super().clean()
        action = data.get("action")
        if action in {"change", "end"} and not data.get("placement"):
            self.add_error("placement", "Choose the placement to change or end.")
        if action in {"create", "change"}:
            if not data.get("building") and "building" not in self.errors:
                self.add_error("building", "Choose the building to designate.")
        validate_campus_building(self, data)
        return data


@login_required
@require_http_methods(["GET", "POST"])
def building_placements(request, pk):
    if not AcademicPolicy.is_global_admin(request.user):
        raise PermissionDenied
    student = get_object_or_404(Student, pk=pk)
    history = StudentBuildingPlacement.objects.filter(campus_placement__student=student).select_related(
        "building", "campus_placement__campus"
    ).order_by("-start_date", "-pk")
    initial = {}
    if request.method == "GET" and not history.exists():
        initial["reason"] = INITIAL_BUILDING_DESIGNATION_REASON
    form = BuildingDecisionForm(request.POST if request.method == "POST" else None, initial=initial)
    form.fields["placement"].queryset = history.filter(ended_by__isnull=True)
    form.fields["building"].queryset = Building.objects.active().filter(
        campus__is_active=True, campus__university__is_active=True,
        campus_id__in=student.campus_assignments.values("campus_id"),
    ).order_by("campus__name", "name", "pk")
    hierarchy_choice_labels(form.fields["building"])
    form.fields["campus"].queryset = campus_choices_for(form.fields["building"].queryset)
    effective = student.campus_assignments.covering_date().first()
    if effective:
        form.initial["campus"] = effective.campus_id
    bind_campus_building(form)
    if form.is_valid():
        data = form.cleaned_data
        kwargs = dict(actor=request.user, student=student, reason=data["reason"])
        try:
            if data["action"] == "end":
                BuildingPlacementService.end(**kwargs, placement_id=data["placement"].pk, end_date=data["effective_date"])
            else:
                kwargs.update(building=data["building"], start_date=data["effective_date"])
                if data["action"] == "change":
                    BuildingPlacementService.change(**kwargs, placement_id=data["placement"].pk)
                else:
                    BuildingPlacementService.authorize(**kwargs)
        except (ConflictError, ValidationError) as exc:
            form.add_error(None, str(exc))
        else:
            messages.success(request, "Building designation decision recorded.")
            return redirect("profiles:student-building-placements", pk=student.pk)
    occupied = active_housing_assignments().filter(
        student=student, status=Assignment.Status.CHECKED_IN,
    ).select_related("bed__room__floor__building__campus").first()
    mismatched = occupied and not history.effective_on(local_date(occupied)).filter(
        building_id=occupied.bed.room.floor.building_id,
    ).exists()
    return render(request, "profiles/students/building_placements.html", {
        "student": student, "form": form, "history": history,
        "commitments": {key: list(records) for key, records in placement_commitments(student).items()},
        "occupied": occupied, "occupancy_mismatch": mismatched,
    })
