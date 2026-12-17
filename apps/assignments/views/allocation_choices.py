from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db.models import Case, Count, Exists, F, OuterRef, Prefetch, Q, Subquery, Value, When
from django.db.models.functions import Abs, Coalesce, Least
from django.shortcuts import redirect
from django.urls import reverse
from django.utils.dateparse import parse_date
from django.utils.functional import cached_property

from apps.accommodations.models import Bed, Building, Floor, Room
from apps.assignments.models import Assignment
from apps.assignments.presentation import scoped_building_labels
from apps.assignments.selectors import operational_bed_positions
from apps.assignments.services.commitment_queries import (
    active_housing_assignments, exclude_committed_beds, open_booking_holds,
    student_allocation_commitments,
)
from apps.core.policies.accommodation_policy import AccommodationPolicy
from apps.core.policies.allocation_policy import AllocationPolicy
from apps.profiles.student.models.building_placement import StudentBuildingPlacement
from apps.profiles.student.models.student_models import Student


def available_beds(building):
    if building is None:
        return Bed.objects.none()
    beds = operational_bed_positions(Bed.objects.for_building(building))
    return exclude_committed_beds(beds).with_hierarchy().order_by(
        "room__floor__floor_number", "room__position", "position", "pk",
    )


def allocation_candidates(building, day):
    """Return students eligible for an advisory roster at the planned arrival."""
    if building is None or day is None:
        return Student.objects.none()
    # The exclusion constraints allow at most one authoritative campus interval
    # per student and one building interval per campus placement on this date.
    # Filter both intervals on the joined row so PostgreSQL does not have to
    # plan nested competing-placement checks for every roster candidate.
    placements = StudentBuildingPlacement.objects.filter(
        building=building,
        building__campus_id=F("campus_placement__campus_id"),
        campus_placement__student_id=OuterRef("pk"),
        campus_placement__history_decision__isnull=True,
        campus_placement__start_date__lte=day,
        start_date__lte=day,
    ).filter(
        Q(campus_placement__end_date__isnull=True) | Q(campus_placement__end_date__gt=day),
        Q(end_date__isnull=True) | Q(end_date__gt=day),
    )
    gender_codes = {
        Building.GenderPolicy.MALE_ONLY: ("M",),
        Building.GenderPolicy.FEMALE_ONLY: ("F",),
    }.get(building.gender_policy, ("M", "F"))
    students = Student.objects.filter(
        Exists(placements),
        *(~Exists(query) for query in student_allocation_commitments(student_id=OuterRef("pk"))),
        user__is_active=True, user__accountStatus="ACTIVE", user__account_type="STUDENT",
        admission_status=Student.AdmissionStatus.ACCEPTED,
        eligibility_status=Student.EligibilityStatus.ELIGIBLE,
        gender__code__in=gender_codes,
    ).exclude(nationality="")
    if building.student_population == Building.StudentPopulation.CHINESE:
        students = students.filter(nationality="CN")
    else:
        students = students.exclude(nationality="CN")
    return students.order_by("student_id", "pk")



def compatible_allocation_rooms(building, students_by_gender, allow_partial):
    """Read room availability using the same commitments as the locked allocator."""
    beds = available_beds(building)
    physical = operational_bed_positions(Bed.objects.filter(room_id=OuterRef("pk")))
    available = beds.filter(room_id=OuterRef("pk"))
    reservations = active_housing_assignments().filter(bed__room_id=OuterRef("pk"))
    holds = open_booking_holds().filter(bed__room_id=OuterRef("pk"))

    def count_beds(query, path):
        return Subquery(query.order_by().values(path).annotate(total=Count("pk")).values("total"))

    rooms = Room.objects.for_building(building).with_floor().annotate(
        operational_count=count_beds(physical, "room_id"),
        available_count=count_beds(available, "room_id"),
        checked_in_count=Coalesce(count_beds(
            reservations.filter(status=Assignment.Status.CHECKED_IN), "bed__room_id",
        ), 0),
    ).filter(available_count__gte=1 if allow_partial else sum(map(len, students_by_gender.values())))

    # Largest compatible subgroup first. The locked write verifies the chosen
    # membership again even if commitments changed after the inventory read.
    matches = []
    for gender, ids in sorted(students_by_gender.items(), key=lambda item: -len(item[1])):
        condition = Q(
            ~Exists(reservations.exclude(student__gender__code=gender)),
            ~Exists(holds.exclude(participant__student__gender__code=gender)),
        )
        if building.gender_policy == Building.GenderPolicy.MIXED:
            configuration = Floor.GenderConfiguration.MALE if gender == "M" else Floor.GenderConfiguration.FEMALE
            condition &= (
                Q(floor__gender_configuration=configuration) |
                Q(floor__gender_configuration=Floor.GenderConfiguration.MIXED) |
                Q(floor__gender_configuration__isnull=True) | Q(floor__gender_configuration="")
            )
        rooms = rooms.annotate(**{f"compatible_{gender}": condition})
        matches.append(When(condition, then=Value(gender)))
    return rooms.annotate(
        matching_gender=Case(*matches),
        offered_count=Least(
            "available_count",
            Case(*(When(matching_gender=gender, then=Value(len(ids))) for gender, ids in students_by_gender.items())),
        ),
    ).filter(matching_gender__isnull=False).prefetch_related(
        Prefetch("beds", queryset=beds, to_attr="allocation_beds"),
    )


def rank_recommendations(rooms, floor_preference, preferred_floor, preferred_capacity):
    order = ["-offered_count"]
    if floor_preference == "lower":
        order.append("floor__floor_number")
    elif floor_preference == "higher":
        order.append("-floor__floor_number")
    elif floor_preference == "number":
        order.append(Abs(F("floor__floor_number") - preferred_floor))
    if preferred_capacity is not None:
        order.append(Abs(F("operational_count") - preferred_capacity))
    return rooms.order_by(*order, "floor__floor_number", "position", "pk")


class AllocationChoicesMixin:
    login_url = "accounts:login"
    strategy = None

    def get(self, request, *args, **kwargs):
        if self.strategy is not None:
            # Resolve scope before forwarding bookmarks to the common entry.
            building = self.selected_building
            query = request.GET.copy()
            if building is not None:
                query["building_id"] = building.pk
            query["method"] = self.strategy
            return redirect(f"{reverse('assignments:allocation-new')}?{query.urlencode()}")
        return super().get(request, *args, **kwargs)

    @cached_property
    def buildings(self):
        actor = self.request.user
        buildings = Building.objects.filter(
            is_active=True, campus__is_active=True, campus__university__is_active=True,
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
    def candidates(self):
        values = self.request.POST if self.request.method == "POST" else self.request.GET
        try:
            day = parse_date(values.get("expected_check_in", ""))
        except ValueError:
            day = None
        return allocation_candidates(self.selected_building, day)

    @cached_property
    def candidate_page(self):
        students = self.match_roster_search(self.candidates)
        return Paginator(students, 50).get_page(self.candidate_page_number)

    def match_roster_search(self, students):
        search = self.candidate_search
        if "," in search:
            identifiers = [value.strip().upper() for value in search.split(",") if value.strip()]
            students = students.filter(student_id__in=identifiers)
        elif search:
            match = Q()
            for word in search.split():
                match &= (
                    Q(first_name__icontains=word) | Q(middle_name__icontains=word)
                    | Q(last_name__icontains=word)
                )
            students = students.filter(match | Q(student_id__iexact=search))
        return students

    @property
    def candidate_search(self):
        return self.request.GET.get("q", "")[:550].strip()

    @property
    def candidate_page_number(self):
        return self.request.GET.get("candidate_page")

    @cached_property
    def student_choices(self):
        if self.request.method == "GET":
            ids = [student.pk for student in self.candidate_page]
        else:
            # Form validation uses the full scoped roster for submitted IDs.
            # Restrict rendering to those IDs so validation errors stay bounded.
            post = self.request.POST
            values = post.getlist("students")[:51] + [post.get("student_id", "")]
            values.extend(post.get(f"selections-{index}-student", "") for index in range(60))
            ids = [int(value) for value in values if value.isascii() and value.isdecimal() and len(value) <= 18]
            ids.extend(student.pk for student in self.candidate_page)
        return self.candidates.filter(pk__in=ids)

    def has_bed_selection(self):
        return any(
            key in ("bed", "bed_id", "selected_beds_by_student", "recommendation", "choose_room", "selected_room")
            or key.startswith(("bed_", "selections-"))
            for key in self.request.POST
        )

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
            **kwargs, candidate_page=self.candidate_page, selected_building=self.selected_building, buildings=self.buildings, strategy=self.strategy,
            can_view_building=self.selected_building is not None and AccommodationPolicy.can_view_building(
                self.request.user, self.selected_building,
            ),
        )
