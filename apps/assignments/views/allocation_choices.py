from django.core.exceptions import PermissionDenied
from django.db.models import F, Q
from django.utils.dateparse import parse_date
from django.utils.functional import cached_property

from apps.accommodations.models import Bed, Building, Floor
from apps.assignments.presentation import scoped_building_labels, student_search
from apps.assignments.services.commitment_queries import exclude_committed_beds
from apps.core.policies.accommodation_policy import AccommodationPolicy
from apps.core.policies.allocation_policy import AllocationPolicy
from apps.profiles.student.models.campus_assignment import StudentAssignCampus
from apps.profiles.student.models.student_models import Student


def available_beds(building):
    if building is None:
        return Bed.objects.none()
    beds = Bed.objects.available().for_building(building).filter(
        room__floor__status=Floor.FloorStatus.ACTIVE,
        room__floor__is_restricted=False,
    ).filter(
        Q(room__bed_configuration_override__bed_count__gte=F("position"))
        | Q(
            room__bed_configuration_override__isnull=True,
            room__floor__bed_configuration_override__bed_count__gte=F("position"),
        )
        | Q(
            room__bed_configuration_override__isnull=True,
            room__floor__bed_configuration_override__isnull=True,
            room__floor__building__default_bed_configuration__bed_count__gte=F("position"),
        ),
    )
    return exclude_committed_beds(beds).with_room().select_related("room__floor__building__campus").order_by(
        "room__floor__floor_number", "room__position", "position",
    )


class AllocationChoicesMixin:
    login_url = "accounts:login"
    strategy = None

    @cached_property
    def buildings(self):
        actor = self.request.user
        buildings = Building.objects.filter(
            is_active=True, campus__is_active=True, campus__university__is_active=True,
            allocation_strategy=self.strategy,
        ).select_related("campus")
        if AllocationPolicy.is_global_admin(actor):
            return scoped_building_labels(buildings)
        building = AllocationPolicy.managed_building(actor)
        if not self.preparation_policy(actor, building):
            raise PermissionDenied("You do not have permission to prepare allocations.")
        return scoped_building_labels(buildings.filter(pk=building.pk))

    @cached_property
    def selected_building(self):
        raw = (
            self.request.POST.get("building_id", "") if self.request.method == "POST"
            else self.request.GET.get("building_id", "")
        )
        if raw.isascii() and raw.isdecimal() and len(raw) <= 18:
            return self.buildings.filter(pk=int(raw)).first()
        if not raw and self.request.method == "GET":
            options = list(self.buildings[:2])
            if len(options) == 1:
                return options[0]
        return None

    @cached_property
    def student_choices(self):
        building = self.selected_building
        if building is None:
            return Student.objects.none()
        placements = StudentAssignCampus.objects.for_campus(building.campus_id)
        day_value = (
            self.request.POST.get("expected_check_in", "") if self.request.method == "POST"
            else self.request.GET.get("expected_check_in", "")
        )
        try:
            day = parse_date(day_value)
        except ValueError:
            day = None
        if day:
            placements = placements.covering_date(day)
        students = Student.objects.filter(
            pk__in=placements.order_by().values("student_id"),
        ).order_by("student_id")
        search = self.request.GET.get("q", "")[:100]
        if "," in search:
            identifiers = [value.strip().upper() for value in search.split(",") if value.strip()]
            students = students.filter(student_id__in=identifiers)
        else:
            students = students.filter(student_search(search, ""))
        return Student.objects.filter(
            pk__in=students.values("pk")[:100],
        ).order_by("student_id")

    def get_form_kwargs(self):
        return {
            **super().get_form_kwargs(), "buildings": self.buildings, "students": self.student_choices,
        }

    def get_initial(self):
        return {
            **super().get_initial(),
            "building_id": self.selected_building,
            "expected_check_in": self.request.GET.get("expected_check_in", ""),
        }

    def get_context_data(self, **kwargs):
        return super().get_context_data(
            **kwargs, selected_building=self.selected_building, buildings=self.buildings, strategy=self.strategy,
            can_view_building=self.selected_building is not None and AccommodationPolicy.can_view_building(
                self.request.user, self.selected_building,
            ),
        )
